# Scaling for large usage

## First distinction: registered users vs concurrent users

A database containing one million registered users is very different from one
million simultaneous API clients. This repository is designed so MySQL can
hold large user/attendance datasets, but no single cPanel server should be
advertised as capable of one million concurrent requests.

## Features already designed for large tables

- BIGINT primary keys.
- InnoDB-compatible migrations.
- Composite indexes matching common lookup/sort patterns.
- Cursor pagination instead of deep `OFFSET` pagination.
- Bounded page sizes.
- Connection pooling with `pool_pre_ping`, `pool_recycle`, timeout and LIFO.
- Append-oriented attendance/audit history.
- Database-enforced single active attendance row.
- Stateless access tokens.
- Optional Redis distributed rate limiting.
- Batch refresh-token cleanup.

## Current cPanel stage

```text
Cloudflare
   -> cPanel Apache/Passenger
   -> a2wsgi
   -> FastAPI
   -> MySQL
```

This exists because cPanel Application Manager is the current hosting
constraint. It is a compatibility deployment, not the final architecture for
extreme concurrency.

## Scale path without rewriting the application

### Stage 1 - current

- cPanel/Passenger
- MySQL InnoDB
- sensible connection pool
- proper indexes

### Stage 2 - higher traffic

- enable Redis
- native Uvicorn/FastAPI ASGI workers
- monitor MySQL slow query log
- add application/APM metrics
- separate database backups from application server

### Stage 3 - horizontal application scale

```text
Cloudflare / Load Balancer
       |       |       |
   API-01  API-02  API-03
       \       |       /
             Redis
               |
          MySQL primary
               |
          read replicas
```

The API workers are stateless, so they can be replicated.

### Stage 4 - very large histories

At very high row counts:

- archive audit data according to Ampec retention policy;
- consider time-based partitioning only after query measurements justify it;
- send analytical/reporting workloads to a replica or warehouse;
- avoid running heavy reporting SQL on the transaction database;
- keep indexes narrow and query plans measured with `EXPLAIN`.

## MySQL connection-pool sizing

Do not set `DB_POOL_SIZE=100` because traffic is high. Every process has its
own pool. If 8 workers each use pool size 10 plus overflow 10, the theoretical
application demand is already 160 connections.

Pool size must be selected against MySQL `max_connections`, number of app
workers, admin/background connections and real latency measurements.

## Redis

For one process, the in-memory rate-limit fallback is acceptable for
development. With multiple workers or servers, configure `REDIS_URL`; otherwise
rate-limit counters are not globally shared.

## Performance rule

Optimize from measurements, not guesses:

1. request latency percentiles;
2. error rate;
3. DB connection saturation;
4. slow-query log;
5. CPU/RAM;
6. rows examined vs rows returned;
7. cache hit rate.

Framework benchmark numbers matter less than correct SQL, indexes, pooling and
horizontal deployment for this workload.
