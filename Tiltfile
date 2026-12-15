# Dev loop on the OrbStack cluster: `make tilt` (or `tilt up`). Replaces `make deploy-local` for
# the services you edit; the base layer (namespaces, secrets, databases, gateway, Jobs) is still
# laid down once by `make deploy-local` and Tilt does not touch it (docs/RUNBOOK.md, "Tilt").
#
# Tilt rebuilds only the image whose inputs changed, and the frontend takes source edits into the
# running Vite dev server without a rebuild. OrbStack's Kubernetes reads the local Docker image
# store, so nothing is pushed to a registry.

allow_k8s_contexts('orbstack')

NS = 'dataagent-service'
DEV = 'deploy/k8s/dev/service/'

# Image name in the manifests -> (Dockerfile, build context). Backend images build from the repo
# root, as `deploy/ansible/roles/k8s_build` does; `.dockerignore` keeps the context small.
BACKEND = {
    'api': 'backend/services/api/Dockerfile',
    'worker-agent': 'backend/services/worker_agent/Dockerfile',
    'worker-ingest': 'backend/services/worker_ingest/Dockerfile',
    'worker-document': 'backend/services/worker_document/Dockerfile',
    'crawler': 'backend/services/crawler/Dockerfile',
    'ml-forecast': 'backend/services/ml_forecast/Dockerfile',
    'python-sandbox': 'backend/services/python_sandbox/Dockerfile',
    # Init container of api, worker-agent, worker-ingest and crawler.
    'migrate': 'backend/alembic/Dockerfile',
}

for name, dockerfile in BACKEND.items():
    docker_build(
        'dataagent/' + name,
        '.',
        dockerfile=dockerfile,
        # Only what the Dockerfiles COPY; an edit under docs/ or frontend/ must not rebuild them.
        only=['backend'],
        ignore=['**/__pycache__', '**/.pytest_cache', '**/.mypy_cache', '**/.ruff_cache'],
    )

# The frontend runs the Vite dev server (Dockerfile.dev), so a source edit is synced into the
# container and picked up by HMR; only a package change rebuilds the image.
docker_build(
    'localhost:5000/dataagent/frontend',
    'frontend',
    dockerfile='frontend/Dockerfile.dev',
    ignore=['node_modules', 'dist'],
    live_update=[
        fall_back_on(['frontend/package.json', 'frontend/package-lock.json']),
        sync('frontend/src', '/app/src'),
        sync('frontend/public', '/app/public'),
    ],
)

# Manifests are the same dev ones deploy-local applies, so the two paths cannot drift.
for name in ['api', 'worker-agent', 'worker-ingest', 'worker-document', 'crawler',
             'ml-forecast', 'python-sandbox', 'frontend']:
    k8s_yaml(DEV + name + '.yaml')

k8s_resource('api', port_forwards=['8290:8290'], labels=['backend'])
for name in ['worker-agent', 'worker-ingest', 'worker-document', 'crawler',
             'ml-forecast', 'python-sandbox']:
    k8s_resource(name, labels=['backend'])
k8s_resource('frontend', labels=['frontend'])
