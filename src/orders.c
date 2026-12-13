/* Deterministic single-connection, in-memory order lookup benchmark. */
#define _POSIX_C_SOURCE 200809L
#include "sqlite3.h"

#include <errno.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct {
    const char *mode;
    uint64_t rows, queries, warmup, seed;
} Options;

typedef struct {
    uint64_t hits, prepares, checksum;
} Results;

static void usage(void) {
    fprintf(stderr,
            "Usage: orders [--mode fresh|reuse] [--rows 1..10000000] "
            "[--queries 1..100000000] [--warmup 0..100000000] "
            "[--seed 0..4294967295]\n");
    exit(2);
}

static uint64_t number(const char *s, uint64_t min, uint64_t max) {
    if (!*s || strspn(s, "0123456789") != strlen(s)) usage();
    errno = 0;
    uintmax_t n = strtoumax(s, NULL, 10);
    if (errno || n < min || n > max) usage();
    return (uint64_t)n;
}

static Options parse_options(int argc, char **argv) {
    Options opt = {"fresh", 200000, 300000, 10000, 20261214};
    for (int i = 1; i < argc; i += 2) {
        if (i + 1 >= argc) usage();
        const char *key = argv[i], *value = argv[i+1];
        if (!strcmp(key, "--mode")) {
            if (strcmp(value, "fresh") && strcmp(value, "reuse")) usage();
            opt.mode = value;
        } else if (!strcmp(key, "--rows")) {
            opt.rows = number(value, 1, 10000000);
        } else if (!strcmp(key, "--queries")) {
            opt.queries = number(value, 1, 100000000);
        } else if (!strcmp(key, "--warmup")) {
            opt.warmup = number(value, 0, 100000000);
        } else if (!strcmp(key, "--seed")) {
            opt.seed = number(value, 0, UINT32_MAX);
        } else {
            usage();
        }
    }
    return opt;
}

static void check(sqlite3 *db, int rc, int expected, const char *op) {
    if (rc == expected) return;
    fprintf(stderr, "%s: expected rc=%d, got rc=%d (%s)\n", op, expected,
            rc, db ? sqlite3_errmsg(db) : sqlite3_errstr(rc));
    exit(1);
}

#define OK(call) check(db, (call), SQLITE_OK, #call)

static uint64_t now_ns(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        perror("clock_gettime");
        exit(1);
    }
    return (uint64_t)ts.tv_sec * UINT64_C(1000000000) + (uint64_t)ts.tv_nsec;
}

static sqlite3_int64 user_id(sqlite3_int64 id) { return 1 + (id * 7919) % 50000; }
static sqlite3_int64 cents(sqlite3_int64 id) { return 100 + (id * 104729) % 999900; }
static sqlite3_int64 status(sqlite3_int64 id) { return id % 5; }

static void populate(sqlite3 *db, uint64_t rows) {
    OK(sqlite3_exec(db,
        "BEGIN; CREATE TABLE orders("
        "order_id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL,"
        "total_cents INTEGER NOT NULL, status INTEGER NOT NULL);",
        NULL, NULL, NULL));
    sqlite3_stmt *insert = NULL;
    OK(sqlite3_prepare_v2(db, "INSERT INTO orders VALUES(?1,?2,?3,?4)",
                          -1, &insert, NULL));
    for (sqlite3_int64 id = 1; id <= (sqlite3_int64)rows; ++id) {
        OK(sqlite3_bind_int64(insert, 1, id));
        OK(sqlite3_bind_int64(insert, 2, user_id(id)));
        OK(sqlite3_bind_int64(insert, 3, cents(id)));
        OK(sqlite3_bind_int64(insert, 4, status(id)));
        check(db, sqlite3_step(insert), SQLITE_DONE, "insert");
        OK(sqlite3_reset(insert));
    }
    OK(sqlite3_finalize(insert));
    OK(sqlite3_exec(db, "COMMIT", NULL, NULL, NULL));
}

/* SplitMix64 keeps the key stream identical across libc implementations. */
static uint64_t next_key(uint64_t *state) {
    uint64_t x = (*state += UINT64_C(0x9e3779b97f4a7c15));
    x = (x ^ (x >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    x = (x ^ (x >> 27)) * UINT64_C(0x94d049bb133111eb);
    return x ^ (x >> 31);
}

static uint64_t mix(uint64_t hash, sqlite3_int64 value) {
    return (hash ^ (uint64_t)value) * UINT64_C(1099511628211);
}

static Results run(sqlite3 *db, const Options *opt, uint64_t count, uint64_t seed) {
    const char *sql = "SELECT user_id,total_cents,status FROM orders WHERE order_id=?1";
    Results r = {0, 0, UINT64_C(14695981039346656037)};
    const int reuse = !strcmp(opt->mode, "reuse");
    sqlite3_stmt *lookup = NULL;
    for (uint64_t i = 1; i <= count; ++i) {
        /* Every hundredth key is outside the table's primary key range. */
        int miss = i % 100 == 0;
        sqlite3_int64 id = (sqlite3_int64)(1 + next_key(&seed) % opt->rows);
        if (miss) id += (sqlite3_int64)opt->rows;

        if (!lookup) {
            OK(sqlite3_prepare_v2(db, sql, -1, &lookup, NULL));
            ++r.prepares;
        }
        OK(sqlite3_bind_int64(lookup, 1, id));
        r.checksum = mix(r.checksum, id);
        if (!miss) {
            check(db, sqlite3_step(lookup), SQLITE_ROW, "lookup first row");
            sqlite3_int64 user = sqlite3_column_int64(lookup, 0);
            sqlite3_int64 amount = sqlite3_column_int64(lookup, 1);
            sqlite3_int64 state = sqlite3_column_int64(lookup, 2);
            if (user != user_id(id) || amount != cents(id) || state != status(id)) {
                fprintf(stderr, "bad result at query %" PRIu64 ", order %" PRId64 "\n",
                        i, (int64_t)id);
                exit(1);
            }
            ++r.hits;
            r.checksum = mix(mix(mix(r.checksum, user), amount), state);
        }
        /* A hit must yield exactly one row, a miss exactly zero. */
        check(db, sqlite3_step(lookup), SQLITE_DONE, "lookup end");
        if (reuse) {
            /* reset retains bindings. The sole parameter is rebound on every lookup. */
            OK(sqlite3_reset(lookup));
        } else {
            OK(sqlite3_finalize(lookup));
            lookup = NULL;
        }
    }
    if (lookup) OK(sqlite3_finalize(lookup));
    return r;
}

int main(int argc, char **argv) {
    Options opt = parse_options(argc, argv);
    sqlite3 *db = NULL;
    int rc = sqlite3_open(":memory:", &db);
    check(db, rc, SQLITE_OK, "open");
    populate(db, opt.rows);
    /* Separate warm-up stream, independent of the timed query sequence. */
    if (opt.warmup) run(db, &opt, opt.warmup, opt.seed ^ UINT64_C(0xa5a5a5a5));
    uint64_t start = now_ns();
    Results r = run(db, &opt, opt.queries, opt.seed);
    uint64_t elapsed = now_ns() - start;
    OK(sqlite3_close(db));
    printf("{\"mode\":\"%s\",\"rows\":%" PRIu64 ",\"queries\":%" PRIu64
           ",\"seed\":%" PRIu64 ",\"warmup\":%" PRIu64 ",\"elapsed_ns\":%" PRIu64
           ",\"hits\":%" PRIu64 ",\"checksum\":\"%016" PRIx64
           "\",\"prepares\":%" PRIu64 ",\"sqlite_version\":\"%s\"}\n",
           opt.mode, opt.rows, opt.queries, opt.seed, opt.warmup, elapsed,
           r.hits, r.checksum, r.prepares, sqlite3_libversion());
    return 0;
}
