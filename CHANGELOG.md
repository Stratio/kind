# Changelog

All notable changes to this project will be documented in this file.

## 0.9.13 (upcoming)

* [PLT-6344] Azure: `upgrade-provisioner.py` installs azurefile-csi-driver without `aznfs` while the nodes are the old ones and
  enables it at the end, once every node has been replaced. Installing it runs `apt-get update` on the node, which fails on
  node images with an expired Kubernetes apt key:
  * the script checks the value in the `csi-azurefile-node` DaemonSet and shows it.
  * if the driver does not start with `aznfs` on the new nodes, the script disables it again with a `[WARN]`.
  * a relaunch after an interruption while `aznfs` is being enabled starts that step over, and it stays disabled while any node
    is below the target minor.
  * NFS volumes with encryption in transit, which need `aznfs`, are named in a `[WARN]`.
  * `installAznfsMount` set in `02-azurefile-csi-driver-helm-chart-override-values` is left as is.
* [PLT-6344] Azure: `upgrade-provisioner.py` sets Kubernetes v1.33.13, v1.34.13 and v1.35.12, the versions of the node images of
  the upgrade guide, so the control plane runs the Kubernetes images those node images carry.

## 0.9.12 (2026-12-18)

* [PLT-6083] EKS (Kubernetes 1.35): `create cluster` and `upgrade-provisioner.py` install the aws-load-balancer-controller chart
  3.8.0, whose default image is v3.8.0; it fixes GHSA-xh24-9qpg-8w28.

* [PLT-4867] Azure: `create cluster` (Kubernetes 1.35) and `upgrade-provisioner.py` install the azuredisk-csi-driver chart
  1.36.3, from the `release-1.36` chart repository (PLT-5825, PLT-5826, PLT-5827, PLT-5828):
  * driver v1.36.3, livenessprobe v2.20.0 and csi-node-driver-registrar v2.18.0.
  * csi-attacher v4.13.1, csi-provisioner v6.4.1, csi-resizer v2.3.1 and csi-snapshotter v8.7.1, set in the chart values by
    both flows; they fix GHSA-xh24-9qpg-8w28 (`github.com/go-openapi/swag/jsonutils`).

## 0.9.11 (2026-12-03)

* [PLT-5600] EKS (Kubernetes 1.35): create and upgrade install the aws-load-balancer-controller chart 3.6.3, whose default
  image is v3.6.3 (closes CVE-2026-39821 and the `golang.org/x/net`, `golang.org/x/text` and ca-certificates findings).
  On upgrade, Flux applies the chart's CRDs (`upgrade.crds: CreateReplace`).

* [PLT-5399] Bump cluster-operator 0.7.7 → 0.7.8 (`golang.org/x/net` v0.62.0: CVE-2026-78663, CVE-2026-78661, CVE-2026-97045).

* [PLT-5570] Docs (operations manual, unmanaged Azure): replacing control-plane nodes (self-healing, `size`/`node_image`/disk
  changes in the `KeosCluster`) now tells how to open the `allow-all-traffic-from-control-plane` GlobalNetworkPolicy before a
  planned change and how to regenerate it with the current control-plane nodes afterwards.
* [fix-documentacion] Docs (versions): the upgrade pages, the 0.7.x → 0.9.x route sheet and the offline image lists carry the
  0.9.11 release (cloud-provisioner 0.9.11, cluster-operator 0.7.8, CAPG 1.6.1-0.4.4) and aws-load-balancer-controller 3.6.3;
  the API reference links the Kubernetes 1.35 API; en/ fixes the pod CIDR ranges in the architecture page and names
  Ubuntu 22.04 in the unmanaged Azure quick start.
* [fix-documentacion] Docs (known issues): the cluster-autoscaler entry no longer limits EKS to clusters upgraded from 0.7.
  It affects the EKS _MachinePool_ groups and the _MachineDeployment_ groups not yet migrated, and the condition is a
  node after the last cluster-autoscaler restart.
* [fix-documentacion] Docs (installation): the worker nodes section no longer points to custom EKS AMIs; EKS rejects
  worker groups with `node_image` and the image is chosen with `ami_type`.
* [fix-documentacion] Docs (installation): the GKE descriptor example no longer pins cluster-operator 0.7.6; a note
  explains that without `cluster_operator_version` the highest chart version in the Helm repository is installed.
* [fix-documentacion] Docs (installation): the Helm repository `type` row lists every accepted value (`ecr`, `acr`, `gar`,
  `generic`).
* [fix-documentacion] Docs (operations manual): new warning in vertical scaling. On EKS (MachinePool groups) and GKE, some
  changes replace the group and leave it without nodes for minutes; on EKS, with a single worker group, the cluster is left
  without nodes and does not recover.
* [fix-documentacion] Docs (operations manual, GKE): declaring a label GKE already set on the node pool does not recreate
  its nodes; only a new label does.
* [fix-documentacion] Docs (release notes): entry for 0.9.10.
* [fix-documentacion] Docs (upgrade): the upgrade image path is `<registry>/stratio/cloud-provisioner-upgrade` (the commands
  had no `stratio/`, a path that does not exist in the registries) and the commands use `0.9.X` with a note to use the
  latest published 0.9 patch.
* [fix-documentacion] Docs (quick start, GKE): Kubernetes version 1.35 instead of 1.28, and `cidr_blocks` no longer claims that
  `gcp_public_cidrs_access_enabled` is always "true" (it defaults to "false"); with the private endpoint, `cidr_blocks`
  only accepts private ranges.
* [fix-documentacion] Docs (quick start, Azure): the "Next steps" section appears once; it was repeated at the end of the
  page.
* [fix-documentacion] Docs (quick start, GKE): the bastion no longer needs a local `cloud-provisioner` image and the create
  command no longer uses `--use-local-stratio-image`; the image is pulled from the registry, as on EKS and Azure.
* [fix-documentacion] Docs (quick start, GKE): new note in "Next steps": the `.kube/config` kubeconfig stops working in less
  than an hour; it points to the operations manual to get a new one.
* [fix-documentacion] Docs (installation): the "Cluster creation" sample output is the step list of a real GKE create; it
  showed steps the binary no longer runs and lacked the Helm, Flux and cleanup steps.
* [fix-documentacion] Docs (quick start, EKS): the create sample output is the step list of a real EKS create with ECR as
  private registry, `create_iam`, cluster-autoscaler and `eks_lb_controller`.
* [fix-documentacion] Docs (quick start, Azure): the create sample output is the step list of a real Azure create with ACR
  as private registry and cluster-autoscaler.
* [fix-documentacion] Docs (quick start, GKE): the create sample output ends with the "Cleaning up temporary cluster" step,
  as a real create does.
* [fix-documentacion] Docs (offline installation, common images): the Calico images come from `docker.io/calico`, not
  `quay.io/calico`; only `tigera/operator` comes from quay.io.
* [fix-documentacion] Docs (installation): Ubuntu 22.04 is no longer described as the Azure controller default, and the
  Elasticsearch note names the Bottlerocket images EKS uses (`vm.max_map_count` 1048576) instead of Amazon Linux 2.
* [fix-documentacion] Docs (offline installation, Azure VMs): the etcd tag is `3.6.6-0` (it has no `v` prefix).
* [fix-documentacion] Docs (operations manual): the EKS token used by the `kw` alias lasts 15 minutes, not 10.
* [fix-documentacion] Docs (API reference, en): the `eks_lb_controller` row renders its name in bold and its default in
  italics, as the other rows.
* [fix-documentacion] Docs (quick start, installation): the create sample outputs show the `cloud-provisioner:0.9.10`
  image.

## 0.9.10 (2026-11-27)

* [PLT-5557] The cloud-provisioner and cloud-provisioner-upgrade images download the CAPG manifests (`metadata.yaml`,
  `infrastructure-components.yaml`) with `curl -f`: a CAPG version without a GitHub release now fails the build instead of
  leaving a "Not Found" page as the manifest.
* [PLT-5557] GKE: node pools with autoscaling keep the size the autoscaler sets. cluster-operator 0.7.6 → 0.7.7
  (quantity applied pool by pool on GKE, edits rejected while a pool is not RUNNING) and cluster-api-provider-gcp
  1.6.1-0.4.3 → 1.6.1-0.4.4 (no node pool resize with autoscaling enabled).
* [PLT-5520] Azure: the azurefile-csi-driver controller no longer runs on control-plane nodes, where the cloud config's
  user-assigned identity (the nodes identity) is not assigned and provisioning fails with `Identity not found`. `create cluster`
  sets `controller.tolerations: {}` in the chart values, as for azuredisk-csi-driver; `upgrade-provisioner.py` sets the same
  value on the release's current values and never skips the azurefile-csi-driver chart, which stays at the same version.
* [PLT-5180] Docs (installation, EKS): the `ecr_pull_through_cache_enabled` prerequisites now include the IAM policy that
  MachinePool nodes need on the `eks-nodegroup` role (JSON and `aws iam create-policy`), how to set it with
  `nodegroup_extra_policy_arn` (only with `create_iam: true`), and its ARN in the `clusterawsadm` example.
* [PLT-5569] Docs (operations manual, GKE): MachinePools of autoscaled groups created with 0.9.9 or earlier lack the
  `cluster.x-k8s.io/replicas-managed-by` annotation; the note says it does not affect autoscaling and how it is added.

## 0.9.9 (2026-11-19)

* [PLT-5299] Bump CAPG (`cluster-api-gcp-controller` image and its `metadata.yaml`/`infrastructure-components.yaml` manifests) 1.6.1-0.4.2 → 1.6.1-0.4.3 (Stratio/cluster-api-provider-gcp#54: zlib CVE-2026-4738 and Go vulnerabilities, Go 1.26.10, `golang.org/x/net` v0.60.0, `go.opentelemetry.io/otel` v1.45.0) in `DEPENDENCIES`, `docs/images`, both Dockerfiles, `pkg/commons/cluster.go` and the `CAPG` constant of `upgrade-provisioner.py`
* EKS `upgrade-provisioner.py`: the second cluster-autoscaler (release `cluster-autoscaler-aws`, cloudProvider aws, for MachinePools)
  now names its Deployment, ServiceAccount, Service, RBAC and PodDisruptionBudget `cluster-autoscaler-aws-cluster-autoscaler`,
  the same names `create cluster` gives the cluster-autoscaler of EKS. The release, its ConfigMaps, lease and status ConfigMap keep
  the name `cluster-autoscaler-aws`.
* [PLT-5381] `upgrade-provisioner.py` (Azure): a worker group scaled to 0 nodes by the cluster-autoscaler no longer stops the upgrade.
  The wait for each group's nodes at every Kubernetes step treated a group with no Node as not converged and failed after its timeout;
  a group whose desired and current replicas are 0 is now converged once its MachineDeployment is.
* [PLT-5382] GKE with `logging_config` on: GKE's `event-exporter` pod (kube-system) is added to the `allow-traffic-to-gcp-imds-capg`
  GlobalNetworkPolicy. The `deny-all-traffic-to-gcp-imds` policy blocked its call to the metadata server, so the pod crash-looped
  as soon as it restarted after the policy was applied and the upgrade pod health check stopped there. New clusters get it from
  `create cluster`; `upgrade-provisioner.py` adds it to existing clusters before its pod health check and restarts the pod. 
* [PLT-5358] `upgrade-provisioner.py` with a private registry (`--private`, or `ClusterConfig.spec.private_registry: true`) no longer
  skips the Cluster API providers when they are at the target version but their images come from another registry: it re-applies
  them with `clusterctl` from the `keos_registry` (under `k8s/` with the ECR pull-through cache). Relaunching an upgrade that ran
  without `--private` now moves CAPI and CAPA/CAPG/CAPZ to the private registry, as it already did for the charts. Providers already
  on the private registry are still skipped. Private mode without a `keos_registry` entry now stops with an explicit error.
* [PLT-5180] EKS descriptor validation: `deploy_autoscaler: true` with `security.aws.create_iam: false` is accepted when the IAM role
  `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io` already has `cluster-autoscaler.cluster-api-provider-aws.sigs.k8s.io` and
  `AmazonEBSCSIDriverPolicy` attached (read with `iam:ListAttachedRolePolicies`); otherwise the error lists the missing policies.
  Before, that combination was always rejected, also when the IAM was in place and for descriptors that set neither field.
* [PLT-5180] cluster-autoscaler on Kubernetes 1.35 is the upstream image again, `registry.k8s.io/autoscaling/cluster-autoscaler:v1.35.3`
  (with a private registry `<keos_registry>/autoscaling/cluster-autoscaler`, under the `k8s/` prefix when the ECR pull-through
  cache is enabled), on `create cluster` and
  in `upgrade-provisioner.py`: v1.35.3 carries the kubernetes/autoscaler#9693 scale-down fix for AWSManagedMachinePool, so the Stratio
  build `stratio/cluster-autoscaler:v1.35.2-0.1` is no longer used.
* [PLT-5180] `upgrade-provisioner.py`: the cluster-operator chart is pulled (to apply its CRDs) before the values ConfigMaps and the
  HelmRelease are touched. When the chart version was missing from the Helm repository, the values had already been written with
  the new image tag and the failure resumed the HelmRelease, so Flux rolled out a cluster-operator pod with an image that does not exist.
* [PLT-5180] `upgrade-provisioner.py` (EKS): the second cluster-autoscaler instance (`cluster-autoscaler-aws`) is installed with
  `replicaCount: 0`. The two instances cannot run together while the cluster has MachineDeployments (see the known issues page),
  so it stays installed but not running until MachinePools are used.
* [PLT-5116] `upgrade-provisioner.py` (EKS): before the upgrade, ensure the `aws-node-annotate-pod-ip` ClusterRole and ClusterRoleBinding that `create cluster` applies since 0.17.0-0.6.0. Clusters created with earlier versions only had the `patch` permission on pods inside the `aws-node` ClusterRole, which the vpc-cni addon rewrites without it when the Kubernetes version bump re-applies it; once CAPA sets `ANNOTATE_POD_IP` again, new pods get no IP address. The step also runs on a relaunch. Drop the unused `patch_clusterrole_aws_node`
* [PLT-5116] `upgrade-provisioner.py` (EKS): before the upgrade, apply the cluster-autoscaler `Role`/`RoleBinding` in `cluster-<name>` that `create cluster` applies since MachinePool support, which adds `get`/`list`/`watch` on `awsmanagedmachinepools`. Clusters created with earlier versions only allowed `awsmachinetemplates`: once the cluster had MachinePools, cluster-autoscaler could not list them, its main loop stopped and the liveness probe restarted it every few minutes
* [PLT-5116] `upgrade-provisioner.py`: with a private registry (`ClusterConfig.spec.private_registry` or `--private`), move the images in the values of the charts it upgrades to the `keos_registry` of `KeosCluster.spec.docker_registries`, as `create cluster` renders them: public hosts (quay.io, docker.io, registry.k8s.io, ghcr.io, public.ecr.aws, mcr.microsoft.com) and a previous private registry (ECR, ACR, GAR, GCR) are replaced, the image path and tag are kept, and every change is printed. The values used to be copied as they were and only the tag changed, so after moving to another registry (e.g. another account) those charts kept pulling from the old one. With a private registry no chart is skipped, so the ones already at their target version are moved too
* [PLT-5116] `upgrade-provisioner.py`: set the flux2 controller image tags of the target chart (`cli` v2.7.5, `helmController` v1.4.5, `kustomizeController` v1.7.3, `sourceController` v1.7.4, as `create cluster` does) and drop the pinned tags of the disabled controllers. Clusters whose flux values pinned older tags kept running the old controllers after the flux2 chart upgrade; flux2 is no longer skipped when already at its target version
* [PLT-5116] `upgrade-provisioner.py`: before `clusterctl upgrade apply`, when the cert-manager `HelmRelease` exists, remove the clusterctl `clusterctl.cluster.x-k8s.io/core=cert-manager` label and `certmanager.clusterctl.cluster.x-k8s.io/version` annotation from the cert-manager objects. clusterctl replaced the Helm-managed cert-manager (v1.21.2) with its own v1.19.1 whenever those objects still carried its label, judging the version by its annotation instead of the running one
* [PLT-5116] `upgrade-provisioner.py`: keep cluster-autoscaler at 0 replicas until the end of the run. The cluster-autoscaler chart upgrade brought it back to its `replicaCount` (2) right after the chart phase, so it was running during the Cluster API provider upgrade and the Kubernetes version bump; the script now scales it to 0 again after the charts. At the end it restores the replicas it found at start (2 when it was already at 0, left by an aborted run) instead of a fixed 2
* [PLT-5116] `upgrade-provisioner.py` (EKS): pin the cluster-autoscaler image to v1.35.2 again, the Stratio build listed in `DEPENDENCIES` and universe 15.1 that carries the kubernetes/autoscaler#9693 scale-down fix for `AWSManagedMachinePool`. The pin had been disabled, so the upgrade left the chart default image (v1.35.0). With a private registry the image is `<keos_registry>/stratio/cluster-autoscaler:v1.35.2` (also with ECR pull-through), so it must be copied there before the upgrade. Under `<keos_registry>/autoscaling/` or `<keos_registry>/k8s/autoscaling/`, an ECR pull-through cache rule for registry.k8s.io serves the upstream v1.35.2 image without the fix (`unknown machine for node` on scale-down)
* [PLT-5160] `create cluster` on Kubernetes 1.35 with a private registry: the cluster-autoscaler image is `<keos_registry>/stratio/cluster-autoscaler:v1.35.2`, also with ECR pull-through (no `/k8s` prefix), for the same reason. On 1.32 and 1.34 the image keeps `<keos_registry>/autoscaling/cluster-autoscaler` (`<keos_registry>/k8s/autoscaling/cluster-autoscaler` with ECR pull-through); the per-minor template now adds that prefix instead of the Go code
* [PLT-5116] `upgrade-provisioner.py`: keep the content of each chart's `02-<release>-helm-chart-override-values` ConfigMap. It used to be rewritten empty for every chart it upgraded, so any user override (image, tolerations, resources…) was lost after the upgrade
* [PLT-5116] `upgrade-provisioner.py` (EKS): at the end of the upgrade, after restoring cluster-autoscaler, when `KeosCluster.spec.control_plane.aws.mp_role_name` is unset and the IAM role `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io` (created by `clusterawsadm bootstrap iam create-cloudformation-stack`) exists, set it, so cluster-operator assigns that role to every `AWSManagedMachinePool`. The script first waits up to 30 minutes for the `KeosCluster` to be ready and `Provisioned`, since its webhook rejects updates before that (e.g. right after a Kubernetes version bump). If the role is missing, the wait times out or the patch fails, the script warns with the command to set it later and continues
* [PLT-5116] `ecr_pull_through.py` and `upgrade-provisioner.py`: when the Helm repository changes, set the `type` of the Flux `HelmRepository` `keos` as `create cluster` does (`oci` for an `oci://` URL, `default` otherwise) and, when the repository moves to another host on ECR, ACR or GAR, drop the `secretRef` left by the previous one (those authenticate through the `provider`, as `create cluster` sets them up without `auth_required`; a path change on the same host keeps it). When `upgrade-provisioner.py` re-applies the `HelmRepository` with each chart, it no longer renders the `secretRef` from secrets-file credentials that belong to another host when the repository is on ECR, ACR or GAR, so the `secretRef` does not come back after the first chart. Only the URL used to change, so moving from an `https://` repository to ECR left `type: default` with an `oci://` URL, Flux rejected it (`URLInvalid`) and cluster-operator was never upgraded. `ecr_pull_through.py --restore` restores the previous `type` and `secretRef` too
* [PLT-5116] `ecr_pull_through.py`: after enabling the flag in the `KeosCluster`, set `docker_registry.ecr_pull_through_cache_enabled: true` in `keos.yaml` (mounted at `/upgrade/keos.yaml`), keeping a copy in the backup that `--restore` puts back. If it cannot (file not mounted or not writable) it prints the error and the manual step, and the final line reports that `keos.yaml` was not updated. The keos CR in `keos-ops` is not changed: the script reminds to set the same value there, since keos-installer requires both to match
* [PLT-5116] Bump the version constants in `upgrade-provisioner.py` (`__version__`/`CLOUD_PROVISIONER` 0.9.8 → 0.9.9) and `DEPENDENCIES`/`docs/images` `cloud-provisioner` to 0.9.9
* [PLT-5116] The `cloud-provisioner-upgrade` image ships `clusterawsadm` from the same CAPA release the upgrade installs (v2.9.3, the version `create cluster` uses on 0.9.x), so `clusterawsadm bootstrap iam create-cloudformation-stack` can be run from the upgrade container. The new `aws-secrets-exec.py` runs it with the AWS access key of the secrets file, the same identity `create cluster` uses for `clusterawsadm`, instead of any mounted AWS profile: `python3 aws-secrets-exec.py -p <vault-password> -- clusterawsadm bootstrap iam create-cloudformation-stack --config <file>`. Its own messages go to stderr, so the command's output can be piped (e.g. `kubectl … -o json | jq`)
* [PLT-5130] `upgrade-provisioner.py` (GKE): activate the service account from the loose fields `keos-installer` writes to `secrets.yml` (`client_email`, `private_key`, `private_key_id`, ...). It was only activated when `secrets.gcp.credentials` carried a `service_account_key`, so with the usual `secrets.yml` gcloud kept the VM default account, the script still printed `Configuring GCP gcloud credentials OK` and, on a VM without the `cloud-platform` scope, the kubeconfig refresh failed with `403 insufficient authentication scopes`. It now fails when `secrets.yml` has no usable service account, or when the active account is not the one in `secrets.yml`
* [PLT-5116] Upgrade docs: the 0.7.x → 0.9.x upgrade page becomes a common page (what is upgraded, common requirements, interactive prompts, final checks) plus one step-by-step runbook per environment, starting with EKS: requirements, permissions, upgrade container, pre-checks, IAM stack update, optional ECR pull-through migration, dry-run, real run, monitoring, post-checks, move to MachinePools and troubleshooting. Validated live by following it literally on 0.7.5 clusters
* [PLT-5179] Upgrade docs: runbooks for Azure VMs and GKE next to the EKS one, linked from the common page and the navigation. The installation page no longer asks to replace the cluster-autoscaler image by hand after `create cluster`
* [PLT-5179] Azure workers role (`stratio-azure-nodes-role.json`, `stratio-azure-nodes-role-rg.json`): add `Microsoft.Compute/disks/delete`. Without it the azuredisk CSI driver, which runs with the workers identity, could not delete the Azure disk of a deleted PVC (403): the PV stayed `Released` and the disk stayed in Azure
* [PLT-5179] Docs for the EKS cluster-autoscaler with provider `aws` (PLT-5180) and the merged 0.9.9 upgrade code:
  installation (`create_iam` required with the autoscaler, `mp_role_name` only `eks-nodegroup`, MachinePools only on EKS, cluster-autoscaler image per Kubernetes minor, its IAM policy outside the IAM stack, `clusterawsadm` "No updates" output);
  upgrade pages (IAM step and permissions, second `cluster-autoscaler-aws` instance, kubeconfig refresh, Azure CCM image at the end, orphan control-plane Node/etcd member cleanup on Azure, GKE label as one patch for all groups);
  operations manual (MachinePool annotation, min/max edit rejections, cluster-autoscaler logs per provider);
  offline image pages aligned with the 0.9.9 images, and the English copy of the GKE runbook
* [PLT-5179] Upgrade docs reviewed against the 0.9.9 code (kind#1063):
  cluster-autoscaler is the upstream `v1.35.3` image (under the `k8s/` path with the ECR pull-through cache) and `cluster-autoscaler-aws` is installed with 0 replicas, with a link to the known issue on double scale-up;
  the MachineDeployment to MachinePool migration is no longer part of the upgrade: the EKS runbook runs `activate-capa-machinepool-features.py` to check that the cluster is ready for MachinePools;
  script details: cluster-operator chart pulled before its values, the `n` answer at the k8s_version prompt, a missing node role only warns, Azure orphan cleanup limits, GKE failure recovery;
  operations manual: the EKS scaling check also covers `quantity` edits of MachinePool groups
* [PLT-5163] `upgrade-provisioner.py`: upgrade flux2 first and in a single Helm upgrade. Since the flux2 values pin the target controller tags, a helm-controller reconcile between the values ConfigMap write and the `HelmRelease` apply (about 3 seconds) could run the old flux2 chart with the new controllers; their `OCIRepository` `v1` CRD did not exist yet, so source-controller and helm-controller kept crashing and no `HelmRelease` was reconciled any more.
  Now the flux2 CRDs of the target chart (rendered from its templates with the cluster values) are applied before the values change, the `HelmRelease` of every chart the script upgrades (flux, cluster-operator, tigera-operator, cluster-autoscaler, cert-manager and the provider charts; never the keos ones) is suspended while its values and chart version change and resumed afterwards, and flux2 is upgraded before the other charts. cluster-operator and cloud-provider-azure also pin their image tag in the values, so they had the same gap.
  A cluster already blocked this way recovers by running the script again with `--skip-preflight-checks` (the pre-flight check stops at the crashing Flux pods)
* [PLT-5163] cluster-autoscaler: the Stratio build with the MachinePool scale-down fix (kubernetes/autoscaler#9693) is tagged `v1.35.2-01`, so it can no longer be mistaken for the upstream `v1.35.2`, which lacks the fix. `create cluster` (Kubernetes 1.35) and `upgrade-provisioner.py` (EKS and Azure) take it from `<keos_registry>/stratio/cluster-autoscaler` also without a private registry; before, `create cluster` without a private registry deployed the upstream image from `registry.k8s.io`. The image must be in the keos registry beforehand
* [PLT-5163] `ecr_pull_through.py`: suspend the cluster-operator `HelmRelease` while the image tag, the Helm repository and the chart version change, also in `--restore`. A helm-controller reconcile in between (about 3.5 seconds) ran the old cluster-operator chart with the new image
* [PLT-5163] `upgrade-provisioner.py` (Azure): the orphaned control-plane `Node`/etcd member check also runs while waiting for the worker nodes. When the control plane finished its rollout before an orphaned `Node` was confirmed (600 seconds), the `Node` stayed; Azure reused its IP for a new control-plane node, whose `calico-node` stopped with "is already using the IPv4 address", and the worker rollout hung on CAPI webhook timeouts.
* [PLT-5163] `upgrade-provisioner.py --dry-run`: with the cluster-operator `HelmRelease` left suspended by an interrupted run, the dry-run also skips the cluster-operator Ready wait at the end; it failed there because the dry-run does not resume it
* [PLT-5163] `upgrade-provisioner.py` (Azure without a private registry): cluster-autoscaler moves to the upstream `registry.k8s.io/autoscaling/cluster-autoscaler:v1.35.2`, as `create cluster` 1.35; EKS, and Azure with a private registry, keep the Stratio build from `<keos_registry>/stratio/cluster-autoscaler`
* [PLT-5180] cluster-autoscaler: the Stratio build is now `v1.35.2-0.1`, built with every cloud provider plus the kubernetes/autoscaler#9693 fix. It replaces `v1.35.2-01` (in 0.9.9-m.2), which was built with `-tags=clusterapi` only, so `cloudProvider: aws` fails with `Unknown cloud provider: aws`.
  It is taken from `<keos_registry>/stratio/cluster-autoscaler` by `create cluster` (Kubernetes 1.35, on EKS and with a private registry) and by `upgrade-provisioner.py` (EKS, and Azure with a private registry). The image must be in the keos registry beforehand
* [PLT-5180] `upgrade-provisioner.py` (EKS): install cluster-operator 0.7.6, which creates the EKS MachinePools without the cluster-autoscaler annotations, and, when cluster-autoscaler is installed, a second one with `cloudProvider: aws` (HelmRelease `cluster-autoscaler-aws`, 2 replicas, its own leader-election lease and its own status ConfigMap `cluster-autoscaler-aws-status`, so that `cluster-autoscaler-status` keeps showing only the `clusterapi` one) that scales the MachinePool ASGs found by the `k8s.io/cluster-autoscaler/enabled` and `k8s.io/cluster-autoscaler/<cluster>` tags. The existing `clusterapi` one keeps scaling the MachineDeployments.
  Before any change, the script creates the IAM policy `cluster-autoscaler.cluster-api-provider-aws.sigs.k8s.io` when missing (the same one `create cluster` creates) and attaches it to the roles `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io` and `nodes.cluster-api-provider-aws.sigs.k8s.io`, since its pods can run on MachinePool or MachineDeployment nodes; the secrets-file identity needs `iam:GetPolicy`, `iam:CreatePolicy`, `iam:ListAttachedRolePolicies` and `iam:AttachRolePolicy`, otherwise the script stops with the commands to run by hand. Other AWS errors are retried up to 3 times, and a policy created meanwhile by another run is reused. It also adds those pods to the `allow-traffic-to-aws-imds` GlobalNetworkPolicy.
  The new cluster-autoscaler is installed at the end of the run, once the cluster is at the target Kubernetes version; on a relaunch it is kept at 0 replicas during the run like the other one. `--dry-run` reports a HelmRelease that does not exist yet instead of waiting for it
* [PLT-5180] `upgrade-provisioner.py` (EKS): when the user of the kubeconfig's current context has a static token (like the kubeconfig `create cluster` writes), refresh it at start with `aws eks update-kubeconfig`, so kubectl gets a new token for every call (`aws eks get-token`). A working kubeconfig with `exec` credentials (e.g. one made by the operator with `aws eks update-kubeconfig`) is used as is.
  It used to refresh only when the first `kubectl get ns` failed. The `create cluster` token expires 15 minutes after it is issued, so a run started inside that window failed later with `Unauthorized` (e.g. right after the Kubernetes version bump).
  When kubectl already works with a static token and the refresh cannot be applied (cluster name not found in the context, `aws eks update-kubeconfig` fails, or kubectl fails with the new kubeconfig, e.g. the secrets-file identity has no access to the cluster), the script puts the previous kubeconfig back, warns that a static token in it can expire during the run with the command to refresh it, and goes on
* [PLT-5180] `create cluster` (EKS): cluster-autoscaler runs with `cloudProvider: aws` instead of `clusterapi` (Kubernetes 1.32 to 1.35). It finds the Auto Scaling groups of the EKS managed node groups by the `k8s.io/cluster-autoscaler/enabled` and `k8s.io/cluster-autoscaler/<cluster>` tags and scales them directly, with the credentials of the node role, so scale-down removes the node the cluster-autoscaler picks.
  On every EKS create with `security.aws.create_iam`, also without `deploy_autoscaler`, the IAM step creates the policy `cluster-autoscaler.cluster-api-provider-aws.sigs.k8s.io` when missing and, after the clusterawsadm stack, attaches it directly to the roles `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io` and `nodes.cluster-api-provider-aws.sigs.k8s.io`, outside the stack. The stack is shared by every cluster of the account and an update detaches the policies its previous template listed and the new one does not, while a policy attached outside the stack is kept, so a later create or stack update with another configuration no longer removes it from the clusters that use it.
  The deploy identity needs `iam:GetPolicy`, `iam:CreatePolicy`, `iam:ListAttachedRolePolicies` and `iam:AttachRolePolicy`; a missing permission stops the create with the AWS message, other AWS errors are retried up to 3 times, and a policy created at the same time by another create in the account is reused. The cluster-autoscaler pods are added to the `allow-traffic-to-aws-imds` GlobalNetworkPolicy, the `clusterapi` Role/RoleBinding in `cluster-<name>` is no longer applied, and an empty `control_plane.aws.mp_role_name` is set to `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io` in the `KeosCluster`
* [PLT-5180] `create cluster` (EKS) validations: worker nodes with `node_image` (MachineDeployments) are rejected, only MachinePools are created; `deploy_autoscaler: true` requires `security.aws.create_iam: true`; `control_plane.aws.mp_role_name` accepts only an empty value or `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io`
* [PLT-5180] `create cluster` on Azure without a private registry (Kubernetes 1.35): cluster-autoscaler is the upstream `registry.k8s.io/autoscaling/cluster-autoscaler:v1.35.2`; before, the Stratio build from the keos registry
* [PLT-5180] `create cluster` on Kubernetes 1.32, 1.33 and 1.34, every provider: cluster-autoscaler is the upstream image of the cluster's minor, `v1.32.7`, `v1.33.6` and `v1.34.5`, as the cluster-autoscaler project recommends. It comes from `registry.k8s.io/autoscaling/cluster-autoscaler`, or with a private registry from `<keos_registry>/autoscaling/cluster-autoscaler` (`<keos_registry>/k8s/autoscaling/cluster-autoscaler` with ECR pull-through). On EKS it keeps `cloudProvider: aws`. Before, 1.32 and 1.34 took the chart default (v1.34.1); the Stratio 1.35 build is only needed by the `clusterapi` provider on MachinePools, which no 1.32–1.34 create uses. With a private registry those images must be in the keos registry beforehand
* [PLT-5180] `upgrade-provisioner.py` (Azure): the orphaned control-plane etcd member check added in PLT-5163 no longer removes a live member. During the Kubernetes 1.33 → 1.34 step, with etcd 3.5 and 3.6 members mixed, the member list came back with empty names and the check removed the member of a running control-plane node (the etcd leader), which left that node out of etcd.
  A member is now an orphan only when its name is not a control-plane Node, its peer URL host is not the address of any control-plane Machine or Node, and its own endpoint does not answer `etcdctl endpoint health`, for the whole confirmation window. A member that answers restarts the window. A member that never started, with no client URL, is still removed after the window
* [PLT-5180] `upgrade-provisioner.py` (Azure): the orphaned control-plane `Node` check added in PLT-5163 no longer deletes the `Node` of a control-plane node that is still joining. A new control-plane `Node` is not the `nodeRef` of its Machine until Cluster API matches them, and it is not Ready until it finishes starting, so a join slower than the 600-second confirmation window had its `Node` deleted.
  A `Node` with no Machine is now deleted only when its `Ready` condition is `Unknown` (its kubelet stopped reporting, as for a control-plane node whose VM is gone) for the whole window. `Ready=False` or no `Ready` condition is never deleted. The 600-second window and the two-control-plane-`Node` minimum are unchanged
* [PLT-5180] `upgrade-provisioner.py` (Azure): at the end of the run, set the cloud-controller-manager and cloud-node-manager image tag of the Kubernetes minor the cluster is at (v1.35.9 on 1.35, as `create cluster` installs it). The chart phase pins the tag of the minor the cluster has at that moment, before the Kubernetes version bump, so a 0.7.x cluster upgraded to 1.35 kept v1.34.2; on a relaunch without a private registry the chart is skipped, already at its version.
  The step updates the `00-cloud-provider-azure-helm-chart-default-values` ConfigMap, requests a reconcile of the `cloud-provider-azure` `HelmRelease`, waits until Flux handles it and the `HelmRelease` is Ready, then waits for the `cloud-controller-manager` Deployment and `cloud-node-manager` DaemonSet rollouts. Nothing changes when the tags already match
* [PLT-5180] `upgrade-provisioner.py`: when a chart changes its Helm repository URL and its version at the same time (azurefile-csi-driver moves to the `release-1.35` chart repository on Azure), Flux could install the previous chart with the new values. helm-controller uses a Ready `HelmChart` artifact without comparing its version with the `HelmRelease` (fluxcd/helm-controller v1.4.5 `internal/controller/helmrelease_controller.go:882-907`); seen once on Azure: azurefile-csi-driver chart 1.31.2 ran with the 1.35.11 sidecar images, its pods crash-looped and the upgrade stopped after the 17-minute wait.
  With the `HelmRelease` still suspended, the script now waits until source-controller has reconciled the latest `HelmRepository` spec and it is Ready (up to 5 minutes; OCI repositories have no index and are not waited for) before applying and resuming the `HelmRelease`. After the Ready wait it also waits until the installed chart version is the target one (up to 15 minutes), so a Ready read from before the upgrade is not taken as done
* [PLT-5180] Azure (Kubernetes 1.35): azurefile-csi-driver 1.35.7 → 1.35.11, from the chart repository of its `release-1.35` branch (the `master` index stops at 1.35.7), in `create cluster` and `upgrade-provisioner.py`. Its images are pinned in the chart values: azurefile-csi v1.35.11, csi-provisioner v6.4.0, csi-resizer v2.3.0, livenessprobe v2.20.0, csi-node-driver-registrar v2.18.0, csi-snapshotter and snapshot-controller v8.7.0. That branch publishes chart 1.35.11 twice, as two packages with different default images, so without the pin the installed sidecars depended on which package Helm resolved.
  `DEPENDENCIES` now lists the Azure images under one entry per chart, since azuredisk-csi-driver 1.34.5 keeps other sidecar versions (csi-provisioner v6.3.0, csi-snapshotter v8.6.0, …). `docs/images/azure/imagenes-azurefile-csi-driver.txt` had the azuredisk snapshotter tag (v8.6.0) instead of the v8.5.0 the 1.35.7 chart installed; it now lists the pinned tags. snapshot-controller is left out of the azurefile inventories: the chart deploys it only with `snapshot.enabled`, which defaults to false and is not set
* [PLT-5180] Bump `DEPENDENCIES` and `docs/images` `cluster-operator` (image and chart) 0.7.5 → 0.7.6, the version `upgrade-provisioner.py` already installs (`CLUSTER_OPERATOR`)

## 0.9.8 (2026-10-16)

* [PLT-5022] Installation docs (Azure VMs): document the extra permissions the deployment user needs to run the Stratio KEOS external-dns prerequisite — new `stratio-azure-keos-dns-role.json` attachment (public and private DNS zones, private zone link to the VNet and role assignments, with their deletes), which complements the deployment user role, and the Microsoft Graph `Application.ReadWrite.OwnedBy` application permission granted by an Entra ID administrator
* `upgrade-provisioner.py` (GKE): `--node-convergence-timeout` now applies to the node pool wait. A second, older copy of that wait (90 minutes in total, without restarting on progress) overrode it, so on GKE the flag had no effect and a node pool rollout still advancing aborted after 90 minutes. Also drop an identical duplicate of the `KeosCluster` settle wait
* [PLT-5023] Bump the version constants in `upgrade-provisioner.py` (`__version__`/`CLOUD_PROVISIONER` 0.9.7 → 0.9.8) and `DEPENDENCIES`/`docs/images` `cloud-provisioner` to 0.9.8

## 0.9.7 (2026-10-15)

* [PLT-5023] tigera-operator and calico-typha no longer tolerate cordoned nodes: their tolerations are the bootstrap set of projectcalico/calico#14027 instead of the blanket `NoSchedule`/`NoExecute` defaults (chart for the operator, operator v1.40.15 for typha), which let the scheduler put the evicted pod back on the node being drained, so a Cluster API drain (Azure VMs control-plane rollout) could loop forever. `create cluster` renders the new list for every supported Kubernetes minor with a template (1.32, 1.34, 1.35), and `upgrade-provisioner.py` replaces the old default on existing clusters (tolerations customised in the override ConfigMap are kept)
* [PLT-5023] Bump the version constants in `upgrade-provisioner.py` (`__version__`/`CLOUD_PROVISIONER` 0.9.6 → 0.9.7) and `DEPENDENCIES`/`docs/images` `cloud-provisioner` to 0.9.7

## 0.9.6 (2026-10-06)

* [PLT-4916] `upgrade-provisioner.py` re-applies `priorityClassName: system-node-critical` to the CAPI and infrastructure provider Deployments (and the kubeadm ones on Azure VMs) after `clusterctl upgrade`, which recreates them without it
* [PLT-4976] Bump the version constants in `upgrade-provisioner.py` (`__version__`/`CLOUD_PROVISIONER` 0.9.5 → 0.9.6) and `DEPENDENCIES`/`docs/images` `cloud-provisioner` to 0.9.6; bump `cluster-operator` image and chart 0.7.4 → 0.7.5 (`CLUSTER_OPERATOR` and its `common_charts` entry, `DEPENDENCIES`, `docs/images`) for the OOMKilled fix (Stratio/cluster-operator#355)

## 0.9.5 (2026-09-28)

* [PLT-4867] Bump `cert-manager` chart and images v1.21.1 → v1.21.2 and the Azure `cloud-controller-manager`/`cloud-node-manager` image v1.35.8 → v1.35.9 (Go dependency CVEs); upgrade image: `yq` v4.45.1 → v4.53.6, `helm` 4.2.4 → 4.3.0, `apt-get upgrade` of the base packages; bump CAPG to 1.6.1-0.4.2 (grpc CVE, OpenSSL rebuild); bump the version constants in `upgrade-provisioner.py` (`__version__`/`CLOUD_PROVISIONER` 0.9.4 → 0.9.5, `CAPG`, `CLUSTER_OPERATOR` and its `common_charts` entry 0.7.3 → 0.7.4) and `DEPENDENCIES`/`docs/images` `cloud-provisioner` to 0.9.5, `cluster-operator` image and chart to 0.7.4 (Stratio/cluster-operator#351) and `cluster-autoscaler` image to `v1.35.2` (see Stratio/kind#981)
* [PLT-4896] Upgrade docs (GKE): document the CAPG reconciliation loop caused by GKE's automatic node pool labels as a pre-upgrade check and known issue of the 0.7.x → 0.9.x route, link it from the upgrade requirements and from the `UPGRADE_NODES` note, and add the `GCPManagedMachinePool` workaround for clusters created with 0.7.x
* [PLT-4793] Document the post-install and post-upgrade override of the cluster-autoscaler image to Stratio's `v1.35.2` build (MachinePool scale-down fix, kubernetes/autoscaler#9693) on EKS clusters with MachinePool groups
* [PLT-4865] Upgrade docs: describe the GKE `k8s_version` bump as the script now runs it (one minor at a time, waiting on the control plane, every node pool and node, and the `KeosCluster`), add GKE monitoring and pre-checks, and document `--control-plane-timeout` and `--node-convergence-timeout`

## 0.9.4 (2026-09-23)

* [PLT-4888] Bump the version constants in `upgrade-provisioner.py`: `__version__`/`CLOUD_PROVISIONER` 0.9.3 → 0.9.4 and `DEPENDENCIES`: cloud-provisioner: 0.9.4
* [PLT-4854] `upgrade-provisioner.py`: new `--control-plane-timeout` and `--node-convergence-timeout` flags (both default to 90 minutes, unchanged). The node timeout now counts minutes without progress instead of total minutes: it restarts every time another node or GKE node pool reaches the target version, so a large cluster no longer aborts while its rollout is still advancing, and a stalled rollout still aborts after the same 90 minutes
* [PLT-4666] Fix the GKE k8s_version bump: GAR helm login, resolve a valid GKE patch version per minor, step the control plane one minor at a time, wait for node pool/kubelet convergence and for KeosCluster to settle before each step
* [PLT-4795] `ExecuteCommand` now retries on transient `etcdserver` timeouts (`etcdserver:.*timed out`, `etcdserver: leader changed`) — a newly joined control-plane etcd member's raft catch-up window could abort `create cluster` at a later step (e.g. the CSI install) with `etcdserver: request timed out`, which the previous retry conditions never matched
* [PLT-4792] Retry create cluster commands on transient etcd timeouts 

## 0.9.3 (2026-09-11)

* [PLT-4667] Update upgrade documentation for cloud-provisioner 0.9
* [Clouds] Sync `DEPENDENCIES` and `docs/images` with the versions pinned in code: EKS addons `aws-ebs-csi-driver` v1.64.0-eksbuild.1, `coredns` v1.13.2-eksbuild.11 and `kube-proxy` v1.35.3-eksbuild.18; `helm` v3.19.0; `aws-load-balancer-controller` image v3.4.0; `cluster-operator` image and chart 0.7.2
* [PLT-4769] Add an upgrade planning index (`operations-manual/upgrade-overview.adoc`) and, below it, the fact sheet for the 0.7.x to 0.9.x upgrade (`operations-manual/upgrade-overview/from-0-7-x-to-0-9-x.adoc`), covering scope, outage, phases, per-provider differences, point of no return, data, rollback and post-upgrade checks

## 0.9.2 (2026-09-09)

* Bump the version constants in `upgrade-provisioner.py`: `__version__`/`CLOUD_PROVISIONER` 0.9.1 → 0.9.2, `CLUSTER_OPERATOR` (and its `common_charts` entry) 0.7.1 → 0.7.2
* [PLT-4760] Fix `apply_chart_crds` ignoring `--dry-run`: the chart pull/login still runs (read-only), but the CRD `kubectl apply` is now skipped with an explicit `DRY-RUN (would apply N CRD file(s))` message instead of silently reporting a false `OK` via `run_command`'s implicit mutating-keyword filter
* [PLT-4759] Fix `apply_chart_crds` failing with 401 Unauthorized when pulling chart CRDs from a `generic` Helm repository with `auth_required: true`; `repo_username`/`repo_password` are now propagated to the `helm pull` command
* [PLT-4766] Stop the upgrade from deploying Calico Whisker and Goldmane; force both from `calico.observability_enabled` (default `false`) instead of inheriting the chart's `true` default
* [PLT-4751] Bump `kindest/local-path-provisioner` v20250214-acbabc1a → v20260820-69b56db7 in `pkg/build/nodeimage/const_storage.go`; sync `docs/images/commons/imagenes-kind.txt`
* [PLT-4444] Vulnerabilidades Clouds 15.1

## 0.9.1 (2026-08-28)

* Bump `DEPENDENCIES`: `kind.cloud-provisioner` 0.17.0-0.8.0 → 0.9.1, `charts.cluster-operator` 0.5.2 → 0.7.1; sync `docs/images/commons/imagenes-kind.txt` to match
* Fix the node image tag resolving to the release candidate image (e.g. `cloud-provisioner:0.9.0-rc.1` instead of `:0.9.0`) on promoted release binaries; the prerelease-stripping regex only covered the retired `-<githash>` format and not the current `-rc.N` one
* Add `security.aws.nodegroup_extra_policy_arn` to attach a customer-managed IAM policy ARN to the `eks-nodegroup` role when `create_iam: true` (e.g. for ECR pull-through cache permissions, which that role can't receive as an inline statement)
* [PLT-4665] Update Azure upgrade procedure
* [PLT-4444] Fix cloud-provisioner stack vulnerabilities
* [PLT-4265] Auto-fix stale `ENIConfig` security groups in `upgrade-provisioner.py` pre-flight checks (PLT-4509 regression on clusters upgraded from before the fix); add `--restore` to `ecr_pull_through.py`; replace `migrate-workers-to-machinepool.py` with the simpler, read-only `activate-capa-machinepool-features.py`

## 0.9.0 (2026-08-13)

* [PLT-4265] Harden `upgrade-provisioner.py` for the cloud-provisioner 0.9.0/K8s 1.35 upgrade path: add `k8s_version` bump support, pre-flight health checks, and controlled recovery on failure; align component versions and dependencies
* [PLT-4603] Allow `ami_type: BOTTLEROCKET_x86_64_NVIDIA` for EKS MachinePool worker nodes (was rejected by the CLI validator, only `BOTTLEROCKET_x86_64` was accepted)
* [PLT-4562] Bump Calico v3.31.5→v3.31.6, tigera-operator controller v1.40.11→v1.40.13 (k8s 1.35 only) to resolve vulnerabilities
* [PLT-4509] Remove redundant ENIConfig generation for EKS clusters using pods_cidr; CAPA already creates it natively with the correct security group, and the manual step could overwrite it with an incorrect one
* [PLT-4515] Fix change-version.sh hardcoding versionPreRelease to SNAPSHOT regardless of the version passed by the release pipeline; the binary now reports its real milestone/release/pre-release version (e.g. `0.9.0-m.3`) instead of always `X.Y.Z-SNAPSHOT.N+hash`
* [PLT-4334] Fix cloud-provisioner crash when CloudFormation stack has no updates to perform (ignore "No updates are to be performed" error from clusterawsadm as success)
* [PLT-4131] Add kubeconfig secret recovery runbooks for GKE (CAPG), EKS (CAPA) and Azure VMs (CAPZ/KCP) in docs/
* [PLT-4264] Downgrade flux2 chart 2.18.4→2.17.2 and components (helm-controller v1.4.5, source-controller v1.7.4, kustomize-controller v1.7.3, flux-cli v2.7.5) for all providers and k8s supported minors
* [PLT-4303] Downgrade CoreDNS: EKS addon v1.13.1-eksbuild.1 (k8s 1.35), GKE image v1.13.1 (k8s 1.35)
* [PLT-4247] Add Kubernetes 1.34 and 1.35 support: EKS (addons, coredns, kube-proxy), Azure VMs (cloud-provider-azure 1.35.3, azuredisk 1.34.4, azurefile 1.35.3, cluster-autoscaler 9.57.0), GKE (coredns v1.13.2); bootstrap cluster updated to kindest/node:v1.35.5
* [PLT-4266] Bump Calico v3.30.2→v3.31.5, tigera-operator controller v1.38.5→v1.40.11, FluxCD chart 2.17.2→2.18.4 (all providers, all supported minors)
* [PLT-4238] Make Calico Whisker and Goldmane observability components optional via `calico.observability_enabled` descriptor field (default: disabled)
* [PLT-4154] - Fix vulnerabilities: CAPI v1.10.10, CAPA v2.9.3, CAPZ v1.21.3, Calico v3.31.5, cert-manager v1.20.2, FluxCD 2.17.2
* [PLT-4161] - Add ecr_pull_through.py migration script and ECR pull-through support in upgrade-provisioner
* [PLT-3963] - Adaptar cloud-provisioner a Semantic Versioning
* [PLT-3091] - Adaptar cloud-provisioner para soportar ECR central: soportar prefijos
* [Fix] Fix clusterawsadm YAML corruption when writing eks.config and add missing IAM permissions (PutRolePolicy, DeleteRolePolicy, GetRolePolicy, ListRolePolicies) to stratio-aws-temp-policy
* [PLT-4154] Downgrade Calico v3.31.5→v3.30.2 and FluxCD flux-cli v2.8.7→v2.7.5 for compatibility
* [PLT-4154] Fix vulnerabilities: CAPI v1.10.10, CAPA v2.9.3, CAPZ v1.21.3, Calico v3.31.5, cert-manager v1.20.2, FluxCD 2.17.2 (flux-cli v2.7.5), cluster-operator 0.6.2
* [PLT-4161] Backport ecr_pull_through_cache_enabled to 0.17.0-0.8.5

## 0.17.0-0.8.4 (2026-03-25)

* [Fix]  Azure image to version V2, GKE coredns version to 1.11.3, Add whisker and goldmane images to list

## 0.17.0-0.8.3 (2026-03-20)

* [PLT-3877] -  cloud-provisioner upgrade,  update cluster-operator version

## 0.17.0-0.8.2 (2026-03-19)

* [PLT-3877] -  [Azure/EKS/GKE] Cloud-Provisioner upgrade

## 0.17.0-0.8.1 (2026-03-13)

* [PLT-3691] -  [Fix] Flux2 chart upgrading provisioner

## Previous development

### Branched to branch-0.8 (2026-02-20)

* [PLT-3794] -  Feature: Add gitops-enabled in keoscluster to avoid FluxCD deployments and asssociated helmreleases  - [`#876`](https://github.com/Stratio/kind/pull/876)
* [PLT-3770] -  Subir Flux a 2.7.5  - [`#873`](https://github.com/Stratio/kind/pull/873)
* [PLT-3777] -  Feature: Adaptate to Semantic Versioning  - [`#875`](https://github.com/Stratio/kind/pull/875)
* [PLT-3697] -  [EKS] Fallo al desplegar "AWS LB controller"  - [`#871`](https://github.com/Stratio/kind/pull/871)
* [PLT-1548] -  [GKE] Activar Workload Identity  - [`#867`](https://github.com/Stratio/kind/pull/867)
* [PLT-3524] -  [GKE] Gestion metadata.labesl en los node-pools  - [`#866`](https://github.com/Stratio/kind/pull/866)
* [PLT-3368] -  Bump cloud-node/controller-manager to version 1.34.2  - [`#864`](https://github.com/Stratio/kind/pull/864)
* [PLT-3365] -  Bump CAPZ to version 1.21.1 & azureserviceoperator to 2.11.0  - [`#863`](https://github.com/Stratio/kind/pull/863)
* [PLT-3360] -  Solucionar vulnerabilidades en las imágenes de cert-manager (cluster-api)  - [`#859`](https://github.com/Stratio/kind/pull/859)
* [PLT-3362] -  bump azurefile csi to version v1.34.1  - [`#862`](https://github.com/Stratio/kind/pull/862)
* [PLT-3363] -  bump azuredisk csi to version v1.33.5  - [`#861`](https://github.com/Stratio/kind/pull/861)
* [PLT-3427] -  [Fix] Condición de Carrera en cloud-provisioner Causa Fallo al Obtener el Kubeconfig del Clúster  - [`#860`](https://github.com/Stratio/kind/pull/860)
* [PLT-3359] -  Bump aws-load-balancer-controller to version 1.14.1  - [`#855`](https://github.com/Stratio/kind/pull/855)
* [PLT-2587] -  [Clouds] Solucionar vulnerabilidades en cloud-provisioner 0.7  - [`#853`](https://github.com/Stratio/kind/pull/853)
* [PLT-3376] -  Bump Flux components  - [`#852`](https://github.com/Stratio/kind/pull/852)
* [PLT-3038] -  Adaptar estructura para soportar multitenant  - [`#847`](https://github.com/Stratio/kind/pull/847)
* [PLT-2887] -  Configuración de cifrado por defecto para EBS  - [`#846`](https://github.com/Stratio/kind/pull/846)
* [PLT-3024] -  Remove use of kube-rbac-proxy form `cluster-operator`  - [`#845`](https://github.com/Stratio/kind/pull/845)
* [PLT-3080] -  Adaptar cloud-provisioner para soportar ECR central  - [`#840`](https://github.com/Stratio/kind/pull/840)
* [PLT-2591] -  Bump CAPZ version to v1.21.0  - [`#839`](https://github.com/Stratio/kind/pull/839)
* [PLT-2587] -  Fix cloud-provisioner vulnerabilities & update components  - [`#838`](https://github.com/Stratio/kind/pull/838)
* [PLT-2953] -  Fix renewal credentials docs  - [`#834`](https://github.com/Stratio/kind/pull/834)
* [PLT-2655] -  Update kube-rbac-proxy repository  - [`#837`](https://github.com/Stratio/kind/pull/837)
* [PLT-2998] -  [Azure] Fix CSI deployment with public repositories  - [`#836`](https://github.com/Stratio/kind/pull/836)
* [PLT-2655] -  Fix cluster-operator & kube-rbac-proxy vulnerabilities  - [`#835`](https://github.com/Stratio/kind/pull/835)
* [PLT-2660] -  Bump CSI Azure to version 1.33.4  - [`#832`](https://github.com/Stratio/kind/pull/832)
* [PLT-2723] -  Bump aws-ebs-csi-driver, coredns, kube-proxy and vpc-cni addons versions  - [`#829`](https://github.com/Stratio/kind/pull/829)
* [PLT-2653] -  Bump cluster-autoscaler version to v1.33.0  - [`#828`](https://github.com/Stratio/kind/pull/828)
* [PLT-2643] -  Bump aws-load-balancer controller version to v2.13.4  - [`#827`](https://github.com/Stratio/kind/pull/827)
* [PLT-2656] -  Bump Tigera Operator version to v3.30.2  - [`#825`](https://github.com/Stratio/kind/pull/825)
* [PLT-2636] -  [Clouds] Solucionar vulnerabilidades en (cluster-api-controller:v1.7.4) ClusterAPI  - [`#826`](https://github.com/Stratio/kind/pull/826)
* [PLT-2664] -  Bump Flux components  - [`#824`](https://github.com/Stratio/kind/pull/824)
* [PLT-2634] -  Bump CAPA version to v2.8.4  - [`#820`](https://github.com/Stratio/kind/pull/820)
* [PLT-2583] -  Clean dependencies to improve vulnerabilities management  - [`#817`](https://github.com/Stratio/kind/pull/817)
* [PLT-2562] -  Fix  image reference during cluster creation  - [`#815`](https://github.com/Stratio/kind/pull/815)
* [PLT-2389] -  Fix  image reference during cluster creation  - [`#808`](https://github.com/Stratio/kind/pull/808)
* [PLT-2379] -  Fix namespace reference  - [`#804`](https://github.com/Stratio/kind/pull/804)
* [PLT-2335] -  Bump cluster-operator to 0.5.2 version  - [`#805`](https://github.com/Stratio/kind/pull/805)
* [PLT-2335] -  No levanta docker keos-installer con parámetro role_arn:'false'  - [`#800`](https://github.com/Stratio/kind/pull/800)
* [PLT-2108] -  Configurar Assume role (STS) de forma manual  - [`#785`](https://github.com/Stratio/kind/pull/785)
* [PLT-2259] -  Revisar la creación del kubeconfig para EKS durante la instalación con cloud-provisioner  - [`#796`](https://github.com/Stratio/kind/pull/796)
* [PLT-1549] -  Activar NodePool SecureBoot  - [`#748`](https://github.com/Stratio/kind/pull/748)
* [PLT-1762] -  [EKS] Soportar instalaciones con Assume Role  - [`#756`](https://github.com/Stratio/kind/pull/756)
* [PLT-2226] -  [cloud-provisioner] Usar repo privado por defecto  - [`#794`](https://github.com/Stratio/kind/pull/794)
* [PLT-2289] -  Add safe-to-evict annotations in Flux pods  - [`#795`](https://github.com/Stratio/kind/pull/795)
* [PLT-2244] -  Bump cluster-operator to 0.5.1 version to upgrade issues  - [`#783`](https://github.com/Stratio/kind/pull/783)
* [PLT-2204] -  Ensure referencing cloud-provisioner image release instead of prerelease version when creating a cluster  - [`#787`](https://github.com/Stratio/kind/pull/787)
* [PLT-2244] -  Deshabilitar CriVolume por defecto en instalación y en operación del cluster  - [`#789`](https://github.com/Stratio/kind/pull/789)
* [PLT-1496] -  Ensure CAPG provisioner version references are set to 1.6.1-0.3.1  - [`#788`](https://github.com/Stratio/kind/pull/788)
* [PLT-2099] -  [Upgrade] Problemas actualización Add-On CoreDNS en actualización de EKS  - [`#777`](https://github.com/Stratio/kind/pull/777)
* [PLT-2139] -  Fix cloud-provisioner upgrade issue when retrying upgrade …  - [`#780`](https://github.com/Stratio/kind/pull/780)
* [PLT-2124] -  Bump cluster-autoscaler to v1.32.0 version and its chart version to 9.46.6  - [`#776`](https://github.com/Stratio/kind/pull/776)
* [PLT-2098] -  Improve kubernetes version checks during cloud-provisioner-upgrade  - [`#772`](https://github.com/Stratio/kind/pull/772)
* [PLT-2052] -  Fix Azure charts versions references  - [`#768`](https://github.com/Stratio/kind/pull/768)
* [PLT-1910] -  Instalar en Azure con infra creada  - [`#758`](https://github.com/Stratio/kind/pull/758)
* [PLT-1958] -  Improve …  - [`#752`](https://github.com/Stratio/kind/pull/752)
* [PLT-1823] -  Improve Clouds credentials management documentation (#707)  - [`#736`](https://github.com/Stratio/kind/pull/736)
* [PLT-1849] -  Fix aws-load-balancer-controller annotation  - [`#732`](https://github.com/Stratio/kind/pull/732)
* [PLT-1652] -  Allow skipping kubernetes intermediate version during upgrade  - [`#718`](https://github.com/Stratio/kind/pull/718)
* [PLT-1849] -  Error 403 sts:AssumeRoleWithWebIdentity en ingress-nginx-controller  - [`#720`](https://github.com/Stratio/kind/pull/720)
* [PLT-1887] -  Dynamic region describe  - [`#714`](https://github.com/Stratio/kind/pull/714)
* [PLT-1621] -  Add kubernetes 1.32 support  - [`#689`](https://github.com/Stratio/kind/pull/689)
* [PLT-1741] -  Bump cluster-operator references to 0.5.0 version. Update EKS addons dependencies documentation  - [`#701`](https://github.com/Stratio/kind/pull/701)
* [PLT-1682] -  Improve kindest/node and stratio-capi-image management  - [`#685`](https://github.com/Stratio/kind/pull/685)
* [PLT-1317] -  Remove non-suported AKS, managed AWS and managed GCP references  - [`#692`](https://github.com/Stratio/kind/pull/692)
* [PLT-1628] -  Fix capz images registry and repository references. Replace cloud-provider-azure …  - [`#686`](https://github.com/Stratio/kind/pull/686)
* [PLT-1394] -  Bump Flux version to 2.14.1  - [`#662`](https://github.com/Stratio/kind/pull/662)
* [PLT-1393] -  Bump Tigera Operator version to v3.29.1  - [`#661`](https://github.com/Stratio/kind/pull/661)
* [PLT-1628] -  Fix coredns, cluster-api-gcp and kube-rbac-proxy image registry and repository references  - [`#675`](https://github.com/Stratio/kind/pull/675)
* [PLT-1332] -  [GKE] Validaciones parámetros GKE  - [`#657`](https://github.com/Stratio/kind/pull/657)
* [PLT-1330] -  CMEK, SA & CIDRs  - [`#642`](https://github.com/Stratio/kind/pull/642)
* [PLT-964] -  Validaciones nuevos parámetros GKE  - [`#626`](https://github.com/Stratio/kind/pull/626)
* [PLT-1156] -  Add deny-all-egress-imds_gnetpol  - [`#629`](https://github.com/Stratio/kind/pull/629)
* [PLT-1309] -  Update docker images requirements documentation. Include stratio-capi-image to cicd flow  - [`#663`](https://github.com/Stratio/kind/pull/663)
* [PLT-719] -  Doc 0.5 to master  - [`#645`](https://github.com/Stratio/kind/pull/645)
* [PLT-1178] -  fix aws-load-balancer-controller  - [`#640`](https://github.com/Stratio/kind/pull/640)




### Branched to branch-0.17.0-0.6 (2024-10-25)

* [Core] Ensure CoreDNS replicas are assigned to different nodes
* [Core] Added the default creation of volumes for containerd, etcd and root, if not indicated in the keoscluster
* [Core] Support k8s v1.30
* [Core] Deprecated Kubernetes versions prior to 1.28
* [PLT-817] Bump Tigera Operator version to v3.28.2
* [PLT-965] Disable managed Monitoring and Logging
* [PLT-806] Support for private clusters on GKE
* [PLT-920] Added use-local-stratio-image flag to reuse local image
* [PLT-917] Replace coredns yaml files with a single coredns tmpl file
* [PLT-929] Removed calico installation as policy manager by helm chart in GKE
* [PLT-911] Support for Disable External Endpoint in GKE
* [PLT-923] Remove path /stratio from container image reference for kube-rbac-proxy image
* [PLT-992] Uncouple CAPX from cloud provisioner and allow to specify versions in clusterconfig
* [PLT-988] Uncouple CAPX from Dockerfile
* [PLT-964] Add GKE Private Cluster Validations
