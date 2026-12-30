# Database is read-only, so writes fail

Root cause: db_readonly_mode

Signals
- Application log: "The MySQL server is running with the --read-only option so it cannot execute this statement" (MySQL error 1290).
- Every pod looks healthy: Running and Ready, no recent restarts. Only user requests that write data fail, often with HTTP 500.
- Requests that only read data still work.

Where to look
Pod status will not show this fault. Start from the alerts, open the logs of the service named there, then follow its dependencies until a log shows the database error.

What it means
read_only or super_read_only is switched on at the database, or writes reach a replica instead of the primary.

Which component to blame
The database workload, not the service that returned HTTP 500.

Source: https://dev.mysql.com/doc/refman/8.0/en/server-system-variables.html
