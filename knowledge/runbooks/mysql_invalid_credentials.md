# Database rejects the login (wrong user or password)

Root cause: mysql_invalid_credentials

Signals
- Application log: "Access denied for user 'name'@'host' (using password: YES)". This is MySQL error 1045.
- The application container exits at start-up, so its pod shows Error or CrashLoopBackOff.
- Usually one service is broken while other services use the same database without trouble.

What it means
The network path is fine: the server was reached and it answered. Only the user name or password is wrong.

How to tell it apart
- "Connection refused" or "Communications link failure" means the server was never reached. Suspect the port or host, not the password.
- "Too many connections" means the login was not even checked. Suspect the database.

Which component to blame
The service whose settings hold the wrong user or password, not the database.

Source: https://dev.mysql.com/doc/mysql-errors/8.0/en/server-error-reference.html
