# Database has no free connections left

Root cause: db_connection_exhaustion

Signals
- "Too many connections" in the logs of the database and of several services at once (MySQL error 1040).
- Many unrelated services crash or restart within the same few minutes.

What it means
All connections allowed by max_connections are in use, so the database turns new clients away. The crashing services are victims.

How to tell it apart
- One broken service with "Access denied" or "Connection refused" has a problem in its own settings.
- Many broken services with the same database error share one cause: the database.

Which component to blame
The database workload, not the services that crash.

Source: https://dev.mysql.com/doc/refman/8.0/en/too-many-connections.html
