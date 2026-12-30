# Sidecar already uses the port that the application needs

Root cause: service_sidecar_port_conflict

Signals
- Application log: "Port N is already in use", "PortInUseException" or "bind: address already in use".
- The pod runs more than one container and shows 1/2 ready: the sidecar is up while the application keeps restarting.
- Events may show a failing readiness or start-up probe, for example "connection refused" on port 15020.

What it means
Containers in one pod share one network address, so two of them cannot listen on the same port. The sidecar started first and took the port.

How to tell it apart
The probe failure is a side effect here. An Istio sidecar rewrites application probes to its own port 15020 under /app-health/, so a probe on 15020 is normal and is not a wrong port. Read the application log before blaming a probe. Then look for the clashing port in the pod annotations, such as a changed statusPort.

Which component to blame
The service whose pod holds both containers.

Source: https://istio.io/latest/docs/ops/configuration/mesh/app-health-check/
Source: https://istio.io/latest/docs/ops/deployment/application-requirements/
