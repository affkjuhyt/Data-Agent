# Argo CD

Production is deployed by Argo CD from `deploy/k8s/overlays/production` (Kustomize over the
`deploy/k8s/production` base). The dev loop is Tilt (`make tilt`); `make deploy-local` lays down
the base layer once. Ansible stays for what Argo does not own (below) until it is retired.

## One-time setup

1. Install Argo CD in the cluster (`argocd` namespace).
2. Let the file-backed ConfigMaps read `deploy/docker` (outside the overlay), in `argocd-cm`:
   `kustomize.buildOptions: --load-restrictor LoadRestrictionsNone`.
3. Give Argo CD read access to the repo (a deploy key).
4. Fill the overlay's example values (`*.example.*`, `203.0.113.10/32`, `REPLACE_WITH_COMMIT`).
   `make k8s-render` builds the overlay and fails while an install value is left.
5. `kubectl apply -f deploy/k8s/argocd/`

## Release

CI builds each changed image tagged with the commit and pushes it, then commits the new tag:

```bash
cd deploy/k8s/overlays/production
kustomize edit set image dataagent/api=registry.example.com/dataagent/api:<sha>
```

Rollback is `git revert` of that commit. Order of a sync: databases, then the Jobs that prepare
them (`migrate`, `db-init`, `minio-init`, `temporal-schema`, hooks of wave 1), then the services
(wave 2), then `setup` and `kong-migration` (PostSync).

## Not in Git, still outside Argo

- **Secrets.** `deploy/k8s/create-secrets.sh` (values from `ansible-vault`) still creates them; the
  workloads fail to start until they exist. Next step: External Secrets Operator reading OpenBao.
- **OpenBao init/unseal**, GPU node and Docker host fixes (`deploy/k8s/fix-*.sh`).
- **Demo seeds** (`SEED_DEMO`), and the two hand-run Jobs `eval` and `postgres-restore`.
