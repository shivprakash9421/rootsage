"""Root causes RootSage can report. Level 1 covers the runtime faults."""

ROOT_CAUSES = {
    "container_memory_limit_too_low": "Container is killed because its memory limit is too small.",
    "liveness_probe_incorrect_protocol": "Liveness probe uses the wrong protocol, e.g. HTTP against a gRPC port.",
    "liveness_probe_incorrect_port": "Liveness probe targets a port the container does not listen on.",
    "liveness_probe_incorrect_timing": "Liveness probe starts too early or tolerates too few failures.",
    "readiness_probe_incorrect_protocol": "Readiness probe uses the wrong protocol.",
    "readiness_probe_incorrect_port": "Readiness probe targets the wrong port.",
    "service_sidecar_port_conflict": "A sidecar container already uses the port the application needs.",
    "mysql_invalid_credentials": "Service connects to MySQL with a wrong user or password.",
    "mysql_invalid_port": "Service connects to MySQL on a wrong port.",
    "db_readonly_mode": "Database is read-only, so writes fail.",
    "db_connection_exhaustion": "Database has no free connections left.",
    "deployment_zero_replicas": "Deployment is scaled to zero, so no pod is running.",
}
