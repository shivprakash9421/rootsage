# Service connects to the database on a wrong port

Root cause: mysql_invalid_port

Signals
- Application log: "Communications link failure", "Connection refused" or "Can't connect to MySQL server on 'host'" (client error 2003).
- The application container exits at start-up, so its pod shows Error or CrashLoopBackOff.
- The database pods are running and other services still reach the database.

What it means
Nothing listens on the address and port that the service used. MySQL listens on 3306 by default, so compare that with the port in the service's settings.

How to tell it apart
- "Access denied" means the server answered. That is a wrong user or password, not a wrong port.
- If many services lose the database at the same moment, suspect the database itself instead of one service's port.

Which component to blame
The service whose settings hold the wrong port, not the database.

Source: https://dev.mysql.com/doc/refman/8.0/en/problems-connecting.html
