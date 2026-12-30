# Deployment is scaled to zero

Root cause: deployment_zero_replicas

Signals
- The deployment list shows READY 0/0 for a service.
- The service has no pod at all, so it is missing from the pod list, and describing its pod or reading its logs returns nothing.
- Services that call it fail with HTTP 500 or 503 although their own pods look healthy.

Where to look
A missing pod is easy to overlook, because the pod list only shows pods that exist. Compare it with the deployment list.

How to tell it apart
- READY 0/1 means one pod is wanted but is not healthy. That is a different fault.
- READY 0/0 means nobody asked for a pod: spec.replicas is 0.

Which component to blame
The service whose deployment shows 0/0.

Source: https://kubernetes.io/docs/concepts/workloads/controllers/deployment/
