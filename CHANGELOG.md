# Changelog

All notable changes to this project will be documented in this file. 

<<<<<<< HEAD
## Unreleased
=======
## 0.10.2 (upcoming)

* [PLT-6089] EKS: `create cluster` and `upgrade-provisioner.py` install the aws-load-balancer-controller chart 3.8.0, whose
  default image is v3.8.0; it fixes GHSA-xh24-9qpg-8w28.

* [PLT-5145] Azure: `create cluster` and `upgrade-provisioner.py` set the azuredisk-csi-driver sidecars to csi-attacher v4.13.1,
  csi-provisioner v6.4.1, csi-resizer v2.3.1 and csi-snapshotter v8.7.1 on top of chart 1.36.3.

* [PLT-5923] Azure: before upgrading CAPZ, `upgrade-providers.py` leaves only the current storage version in
  `status.storedVersions` of the Azure Service Operator CRDs, since the API server rejects a CRD that drops a stored version.
  A relaunch with the providers at target waits for Azure Service Operator to be available, and
  `keoscluster-controller-manager` is scaled back to 2 replicas once it carries the target image. The final verification
  accepts the deletion of MachineSets that had 0 replicas, which Cluster API v1.13 removes.

## 0.10.1 (2026-12-03)
>>>>>>> 83fd061d ([PLT-5923] Azure: settle Azure Service Operator storedVersions before upgrading CAPZ (#1123))

* [PLT-6089] EKS: `create cluster` and `upgrade-provisioner.py` install the aws-load-balancer-controller chart 3.8.0, whose
  default image is v3.8.0; it fixes GHSA-xh24-9qpg-8w28.

* [PLT-5145] Azure: `create cluster` and `upgrade-provisioner.py` set the azuredisk-csi-driver sidecars to csi-attacher v4.13.1,
  csi-provisioner v6.4.1, csi-resizer v2.3.1 and csi-snapshotter v8.7.1 on top of chart 1.36.3.

<<<<<<< HEAD
* [PLT-5557] The cloud-provisioner and cloud-provisioner-upgrade images download the CAPG manifests (`metadata.yaml`,
  `infrastructure-components.yaml`) with `curl -f`: a CAPG version without a GitHub release now fails the build instead of
  leaving a "Not Found" page as the manifest.
* [PLT-5023] `DEPENDENCIES` and `docs/images/commons/imagenes-kind.txt` pin the `cloud-provisioner` image to the next milestone, 0.10.0-m.6 (they were left on 0.10.0-m.2)
* [PLT-4980] Enable Dependabot version updates for the Go modules of `master` (daily, minor and patch in one group, 7-day cooldown, no automatic merge); see `docs/dependabot/README.md`
* [PLT-4977] Update Go dependencies (minor/patch): `aws-sdk-go-v2` v1.19.0 → v1.47.1 (`config` v1.33.6, `service/ec2` v1.337.0, `service/ecr` v1.66.1), Azure SDK `azcore` v1.17.0 → v1.23.2 / `azidentity` v1.8.2 → v1.13.1, `google.golang.org/api` v0.264.0 → v0.299.0, `containers/image/v5` v5.36.2, `cobra` v1.10.2 and the rest of the module graph; `shellescape` moves to its new module path `al.essio.dev/pkg/shellescape` v1.6.1; drop the `dive` validation tag from the struct-typed descriptor fields (`control_plane`, `cluster_config_ref`, `cri_volume`, `etcd_volume`) — `go-playground/validator` v10.30 panics on `dive` over a non-slice field 
=======
* [PLT-5399] Bump cluster-operator 0.8.0 → 0.8.1 (`golang.org/x/net` v0.62.0: CVE-2026-78663, CVE-2026-78661, CVE-2026-97045).

* [PLT-5145] Docs 0.10 reviewed against live 0.10.0 runs: known issues page, upgrade, installation, quick start, operations manual, offline images, API reference and release notes.
* [PLT-5014] Docs 0.10 offline images: the Calico `whisker` image and the azuredisk-csi-driver `snapshot-controller` image are no longer listed,
  since neither is deployed with the values `create cluster` sets.
* [PLT-5014] Docs 0.10 carry the 0.10.1 release: cluster-operator 0.8.1 as the target of both upgrade steps and the
  `--cluster-operator` default of `upgrade-providers.py`, the cloud-provisioner 0.10.1 image in the offline list and the
  sample create outputs.
* [PLT-5180] Docs for the EKS cluster-autoscaler with provider `aws` on 0.10:
  installation (`create_iam` required with the autoscaler, `mp_role_name` only `eks-nodegroup`, MachinePools only on EKS, cluster-autoscaler image per Kubernetes minor, its IAM policy on `eks-nodegroup` outside the IAM stack);
  upgrade page (EKS MachineDeployments must be migrated on 0.9.x first, IAM step and permissions, one cluster-autoscaler with provider `aws`, `keos.yaml` mount for `ecr_pull_through.py`, orphan control-plane Node/etcd member cleanup on Azure);
  operations manual (MachinePool annotation, min/max edit rejections, cluster-autoscaler logs per provider);
  `iam:UpdateAssumeRolePolicy` in the temporary AWS policy, `Microsoft.Compute/disks/delete` in the Azure workers role, offline cluster-autoscaler and azurefile-csi-driver 1.35.11 images
* [PLT-4916] Upgrade docs: document the second step of the 0.9.x → 0.10.x route, `upgrade-provisioner.py` to Kubernetes 1.37 (summary, prerequisites incl. no `MachineDeployment` groups on EKS, per-provider differences, point of no return, Azure `--node-image-map` with the 1.36.5 and 1.37.1 images), and update the offline image lists (Calico v3.33.0 with its CRD chart, cert-manager v1.21.2, cluster-autoscaler v1.36.1-0.1, Azure CSI drivers and CCM v1.37.0, GKE CoreDNS v1.14.6)
* [PLT-5014] Upgrade docs for 0.9.x → 0.10.x: drop what no longer applies to the 0.10 `upgrade-provisioner.py`, which no longer upgrades the providers with `clusterctl` (dry-run tip, `--k8s-version`, `kubectl get providers` monitoring); the MachineDeployment to MachinePool migration no longer uses `activate-capa-machinepool-features.py`, since any 0.9.x cluster already has the cluster-operator and CAPA versions and feature gates, and MachinePools are available since 0.9.x; the EKS final check expects every worker group to be a MachinePool; the container section names the scripts that use it; recovery links the right `--restore` note; GKE `capg` log check; cluster-autoscaler goes back to its previous replica count at the end of the run
* [PLT-5014] cluster-autoscaler docs: `upgrade-provisioner.py` leaves the Stratio `v1.36.1-0.1` image on EKS, and on Azure VMs with a private registry (it must be in `<registry>/stratio/cluster-autoscaler` beforehand), and the offline image list points to `stratio-releases.repo.stratio.com`
* [PLT-5014] Upgrade docs review for 0.9.x → 0.10.x: durations stated as minimums from test environments (including the 1.37 jumps), `upgrade-providers.py` also moves cluster-operator, the pre-check also rejects cordoned nodes, EKS minor stepping attributed to CAPA, the Azure node images marked as Platform test images (final ones from PIT) and the node-image Kubernetes and etcd versions set to 1.37, the GKE channel check uses `get-server-config` with `jq`, the Stratio cluster-autoscaler image added to the registry checklist, and wording fixes in the route page and upgrade steps
* [PLT-4931] Upgrade docs: document `upgrade-providers.py` (prerequisites, container, flags, dry-run, steps, `--resume-from`, verification, EKS and GKE kubeconfig) and add the 0.9.x → 0.10.x route to the upgrade planning index with its fact sheet
* [PLT-4931] Offline installation docs: Cluster API v1.13.8, CAPA v2.13.1, CAPZ v1.26.2 (ASO v2.18.0), CAPG `1.13.1-0.1.0` and cluster-operator 0.8.0
* [PLT-5570] Docs (operations manual, unmanaged Azure): replacing control-plane nodes (self-healing, `size`/`node_image`/disk
  changes in the `KeosCluster`) now tells how to open the `allow-all-traffic-from-control-plane` GlobalNetworkPolicy before a
  planned change and how to regenerate it with the current control-plane nodes afterwards.
>>>>>>> d5475c8b ([PLT-5607][PLT-5399] cluster-operator 0.8.1 and cloud-provisioner 0.10.1 (#1109))

## 0.10.0 (upcoming)

<<<<<<< HEAD
=======
* [PLT-5557] GKE: node pools with autoscaling keep the size the autoscaler sets. cluster-operator 0.8.0-m.3 → 0.8.0
  (quantity applied pool by pool on GKE, edits rejected while a pool is not RUNNING) and cluster-api-provider-gcp
  1.13.1-0.1.0-M2 → 1.13.1-0.1.0 (no node pool resize with autoscaling enabled). The upgrade image also keeps the
  CAPG 1.6.1-0.4.4 metadata (`ARG CAPG`, `CAPG_KEEP_VERSIONS`) for clusters coming from cloud-provisioner 0.9.10.
* [PLT-5557] The cloud-provisioner and cloud-provisioner-upgrade images download the CAPG manifests (`metadata.yaml`,
  `infrastructure-components.yaml`) with `curl -f`: a CAPG version without a GitHub release now fails the build instead of
  leaving a "Not Found" page as the manifest.
* [PLT-5526] `upgrade-providers.py` stops every cluster-autoscaler during the migration: the `clusterapi` one and the
  `aws` ones of EKS. The `aws` ones go back to their replicas after the final verification, so no scaling changes the
  nodes while the script checks the result; on a `--resume-from` relaunch they take the replicas from that backup when
  the interrupted run left them at 0. The verification waits up to 5 minutes for the `KeosCluster` to be
  ready/Provisioned before failing.
>>>>>>> 04d0e921 ([PLT-5557] Pin final versions for 0.10.0: cluster-operator 0.8.0 and CAPG 1.13.1-0.1.0 (#1097))
* [PLT-5520] Azure: the azurefile-csi-driver controller no longer runs on control-plane nodes, where the cloud config's
  user-assigned identity (the nodes identity) is not assigned and provisioning fails with `Identity not found`. `create cluster`
  sets `controller.tolerations: {}` in the chart values, as for azuredisk-csi-driver; `upgrade-provisioner.py` sets the same
  value on the release's current values and never skips the azurefile-csi-driver chart, which stays at the same version.
* [PLT-5510] `upgrade-provisioner.py` with Capsule 1.0.x, which generates its webhooks from `CapsuleConfiguration default`
  (`spec.admission`): the system namespaces are excluded from Capsule's namespace webhooks there, and the original
  `objectSelector` of each one is put back at the end; Capsule 0.x keeps its webhook configurations as before.
  On EKS the exclusion stays until the EKS add-ons, which EKS updates after the `k8s_version` bump, are ACTIVE: the
  script now waits for every add-on of the `AWSManagedControlPlane` to be ACTIVE at its version and the control plane
  Ready (30 min), and fails naming the add-on and its issue otherwise. The backup also saves `CapsuleConfiguration default`.
* [PLT-5145] `upgrade-providers.py` migrates clusters without a private registry: CAPI, CAPA and CAPZ keep the images of
  their manifests and CAPG comes from `<keos_registry>/stratio`, as `create cluster` does; new `--private` flag, as in
  `upgrade-provisioner.py`, to take every provider from the `keos_registry`. It stops before any change only when the
  `KeosCluster` has no `keos_registry` entry and the cluster is private or on GKE.
* [PLT-5145] `upgrade-providers.py` can be relaunched after the cluster-operator HelmRelease upgrade failed: it keeps the
  image tag an earlier run already set in `00-cluster-operator-helm-chart-default-values` and goes on with the HelmRelease.
* [PLT-5299] GKE: CAPG `1.13.1-0.1.0-M2` on create and as the `upgrade-providers.py` target; the upgrade image ships the CAPG
  `1.6.1-0.4.3` manifests (the version clusters created with 0.9.9 run) and uses it in its `clusterctl` local repository.
  `DEPENDENCIES`/`docs/images` pin the next milestones, `cloud-provisioner` 0.10.0-m.14 and `cluster-operator` 0.8.0-m.3,
  which `upgrade-providers.py` and `upgrade-provisioner.py` install by default.
* [PLT-5145] Latest versions compatible with Kubernetes 1.37 on every provider and minor (1.35, 1.36, 1.37), `create cluster` and `upgrade-provisioner.py`:
  Cluster API, kubeadm providers and `clusterctl` v1.13.6 → v1.13.8; CAPA and `clusterawsadm` v2.13.0 → v2.13.1; CAPZ v1.26.1 → v1.26.2 (bundled ASO v2.18.0);
  cert-manager chart and images v1.21.2 → v1.21.3; Calico (tigera-operator and `crd.projectcalico.org.v1` charts) v3.33.0 → v3.33.1 with tigera-operator v1.44.1;
  cluster-autoscaler chart 9.59.0 → 9.60.0 (images unchanged); aws-load-balancer-controller chart and image 3.4.0 (1.35) / 3.4.3 → 3.6.3;
  azuredisk-csi-driver 1.34.5 (1.35) / 1.36.0 → 1.36.3, from the chart index of its `release-1.36` branch; cloud-provider-azure chart 1.35.3 (1.35) / 1.36.0 → 1.37.4
  with the cloud-controller-manager/cloud-node-manager images v1.35.14, v1.36.11 and v1.37.5 per minor.
  Bootstrap image: Helm v3.22.1 with the `helm-s3` plugin pinned to v0.17.2, AWS CLI 2.41.1. Upgrade image: Helm v3.22.1 (same major as the bootstrap image),
  `kubectl` 1.37.2, `yq` v4.54.3, AWS CLI 2.41.1; the backup runs the `clusterctl-<CAPI version>` binary the image ships. Go 1.26.11. `DEPENDENCIES`/`docs/images` updated
* [PLT-5382] GKE with `logging_config` on: GKE's `event-exporter` pod (kube-system) is added to the `allow-traffic-to-gcp-imds-capg`
  GlobalNetworkPolicy. The `deny-all-traffic-to-gcp-imds` policy blocked its call to the metadata server, so the pod crash-looped
  as soon as it restarted after the policy was applied and the upgrade pod health check stopped there. New clusters get it from
  `create cluster`; `upgrade-provisioner.py` adds it to existing clusters before its pod health check and restarts the pod.
* [PLT-5358] `upgrade-provisioner.py` with a private registry (`--private`, or `ClusterConfig.spec.private_registry: true`): when the Cluster API
  providers are at the target version but their images come from another registry, it re-applies them with `clusterctl` at the same versions
  from the `keos_registry` (under `k8s/` with the ECR pull-through cache), as it does for the charts. Providers already on the private
  registry are skipped. Private mode without a `keos_registry` entry stops with an explicit error.
* [PLT-5381] `upgrade-provisioner.py` (Azure): a worker group scaled to 0 nodes by the cluster-autoscaler no longer stops the upgrade.
  The wait for each group's nodes at every Kubernetes step treated a group with no Node as not converged and failed after its timeout;
  a group whose desired and current replicas are 0 is now converged once its MachineDeployment is.
* [PLT-5234] `upgrade-provisioner.py` (GKE): target Kubernetes 1.37, as on EKS and Azure. GKE was capped at 1.36 because 1.37 was only in the RAPID channel; it is now in REGULAR and EXTENDED too, and `--k8s-version 1.37` was rejected
* [PLT-5180] `create cluster` (EKS): the cluster-autoscaler runs with `cloudProvider: aws` and scales the MachinePool Auto Scaling groups found by the cluster tags. Its image, on every provider, is the upstream `registry.k8s.io/autoscaling/cluster-autoscaler` of the cluster minor (`v1.35.3` on Kubernetes 1.35, `v1.36.2` on 1.36, `v1.37.0` on 1.37, all with the kubernetes/autoscaler#9693 scale-down fix for AWSManagedMachinePool); with a private registry `<keos_registry>/autoscaling/cluster-autoscaler`, under the `k8s/` prefix when the ECR pull-through cache is enabled.
  The policy `cluster-autoscaler.cluster-api-provider-aws.sigs.k8s.io` is created when missing and attached to the `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io` role after the clusterawsadm stack, outside it. The deploy identity needs `iam:GetPolicy`, `iam:CreatePolicy`, `iam:ListAttachedRolePolicies` and `iam:AttachRolePolicy`. The cluster-autoscaler pods are added to the `allow-traffic-to-aws-imds` GlobalNetworkPolicy, the `clusterapi` Role/RoleBinding is no longer applied on EKS, and an empty `control_plane.aws.mp_role_name` is set to the eks-nodegroup role in the `KeosCluster`
* [PLT-5180] `create cluster` (EKS) validations: worker nodes with `node_image` (MachineDeployments) are rejected, only MachinePools are created; `control_plane.aws.mp_role_name` accepts only an empty value or `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io`
* [PLT-5180] EKS descriptor validation: `deploy_autoscaler: true` with `security.aws.create_iam: false` is accepted when the IAM role
  `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io` already has `cluster-autoscaler.cluster-api-provider-aws.sigs.k8s.io` and
  `AmazonEBSCSIDriverPolicy` attached (read with `iam:ListAttachedRolePolicies`); otherwise the error lists the missing policies.
* [PLT-5180] `upgrade-provisioner.py` (EKS): the cluster ends with one cluster-autoscaler, the release `cluster-autoscaler` with `cloudProvider: aws`. A clusterapi one is switched to aws and the second release `cluster-autoscaler-aws` of the 0.9 upgrade is removed, with its values ConfigMaps, its status ConfigMap and its Lease; when an interrupted 0.9 upgrade left that `HelmRelease` suspended, it is resumed first, since helm-controller does not uninstall a suspended release (`--dry-run` only reports it). Before any change it ensures the cluster-autoscaler policy on the eks-nodegroup role and the IMDS allow, as `create cluster`. A MachineDeployment still on the cluster is no longer autoscaled. The deploy identity in `secrets.yml` needs the same four IAM permissions as `create cluster`
* [PLT-5180] `upgrade-provisioner.py` (EKS): when the user of the kubeconfig's current context has a static token (like the kubeconfig `create cluster` writes), refresh it at start with `aws eks update-kubeconfig`, so kubectl gets a new token for every call. A working kubeconfig with `exec` credentials is used as is. It used to refresh only when the first `kubectl get ns` failed, so a run started within 15 minutes of the create failed later with `Unauthorized`. When the refresh cannot be applied, the previous kubeconfig is put back and the run goes on with a warning and the command to refresh it
* [PLT-5180] `upgrade-provisioner.py`: cluster-autoscaler image as `create cluster` for the target Kubernetes minor (`v1.35.3`, `v1.36.2` or `v1.37.0`): `registry.k8s.io/autoscaling/cluster-autoscaler`,
  or with a private registry `<keos_registry>/autoscaling/cluster-autoscaler`, under the `k8s/` prefix when the ECR pull-through cache is enabled
* [PLT-5180] `upgrade-provisioner.py`: the cluster-operator chart is pulled (to apply its CRDs) before its `HelmRelease` is suspended and the values
  ConfigMaps are written. When the chart version is missing from the Helm repository, the run stops before the cluster-operator `HelmRelease` and its values change
* [PLT-5180] `upgrade-provisioner.py` (Azure): the orphaned control-plane etcd member check no longer removes a live member. A member is an orphan only when its name is not a control-plane Node, its peer URL host is not the address of any control-plane Machine or Node, and its own endpoint does not answer `etcdctl endpoint health`, for the whole confirmation window
* [PLT-5180] `upgrade-provisioner.py` (Azure): the orphaned control-plane `Node` check no longer deletes the `Node` of a control-plane node that is still joining. A new control-plane `Node` is not the `nodeRef` of its Machine until Cluster API matches them, and it is not Ready until it finishes starting, so a join slower than the 600-second confirmation window had its `Node` deleted
* [PLT-5180] `upgrade-provisioner.py` (Azure): at the end of every run, set the cloud-controller-manager and cloud-node-manager image tag of the Kubernetes minor the kube-apiserver runs (v1.36.6 on 1.36, v1.37.0 on 1.37). It was re-pinned only when that run bumped the version, so a relaunch after the bump, where the chart is skipped, kept the tag of the minor the cluster had before the bump. When the kube-apiserver is not yet on the `KeosCluster` minor it warns and skips, so the cloud-controller-manager is never newer than the kube-apiserver; nothing is written when both already carry the tag
* [PLT-5180] Azure: azurefile-csi-driver 1.35.7 → 1.35.11 (`create cluster` on Kubernetes 1.35 to 1.37 and `upgrade-provisioner.py`), from the chart index of its `release-1.35` branch, with the images pinned: azurefile-csi v1.35.11, csi-provisioner v6.4.0, csi-resizer v2.3.0, livenessprobe v2.20.0, csi-node-driver-registrar v2.18.0, csi-snapshotter and snapshot-controller v8.7.0
* [PLT-5180] `upgrade-provisioner.py`: when a chart changes its Helm repository URL and its version at the same time (azurefile-csi-driver moves to the `release-1.35` chart repository on Azure), Flux could install the previous chart with the new values, since helm-controller uses a Ready `HelmChart` artifact without comparing its version with the `HelmRelease`. After applying the `HelmRepository`, the script now waits until source-controller has reconciled its latest spec and it is Ready (up to 5 minutes; OCI repositories have no index and are not waited for) before applying the `HelmRelease`, and after the Ready wait it waits until the installed chart version is the target one (up to 15 minutes)
* [PLT-5163] `upgrade-provisioner.py`: the `HelmRelease` of every chart the script upgrades is suspended while its values and chart version change and resumed right after the `HelmRelease` apply. The values `ConfigMap` was written before the new chart version, and charts such as cluster-operator, tigera-operator, cluster-autoscaler, cloud-provider-azure and azurefile-csi-driver pin image tags in those values, so a helm-controller reconcile in between ran the old chart with the new images. A chart skipped as already at its version has a suspend left by an interrupted run resumed; in `--dry-run` a leftover suspend skips the Ready wait
* [PLT-5163] `ecr_pull_through.py`: suspend the cluster-operator `HelmRelease` while the image tag, the Helm repository and the chart version change, also in `--restore`. A helm-controller reconcile in between ran the old cluster-operator chart with the new image
* [PLT-5116] `upgrade-provisioner.py`: keep the content of each chart's `02-<release>-helm-chart-override-values` ConfigMap. It was rewritten empty for every chart the script upgraded, so any user override (image, tolerations, resources…) was lost after the upgrade; it is now only created when missing
* [PLT-5116] `upgrade-provisioner.py`: with a private registry (`ClusterConfig.spec.private_registry` or `--private`), move the images in the values of the charts it upgrades to the `keos_registry` of `KeosCluster.spec.docker_registries`, as `create cluster` renders them: public hosts (quay.io, docker.io, registry.k8s.io, ghcr.io, public.ecr.aws, mcr.microsoft.com) and a previous private registry (ECR, ACR, GAR, GCR) are replaced, the image path and tag are kept, and every change is printed. The values used to be copied as they were, so after moving to another registry (e.g. another account) those charts kept pulling from the old one
* [PLT-5116] `ecr_pull_through.py` and `upgrade-provisioner.py`: when the Helm repository changes, set the `type` of the Flux `HelmRepository` `keos` as `create cluster` does (`oci` for an `oci://` URL, `default` otherwise) and, when the repository moves to another host on ECR, ACR or GAR, drop the `secretRef` left by the previous one (those authenticate through the `provider`; a path change on the same host keeps it). Only the URL used to change, so moving from an `https://` repository to ECR left `type: default` with an `oci://` URL, Flux rejected it (`URLInvalid`) and cluster-operator was never upgraded. `ecr_pull_through.py --restore` restores the previous `type` and `secretRef` too. When `upgrade-provisioner.py` re-applies the `HelmRepository` with each chart, it no longer renders the `secretRef` from secrets-file credentials that belong to another host
* [PLT-5116] `upgrade-provisioner.py`: keep cluster-autoscaler at 0 replicas until the end of the run on every provider. The cluster-autoscaler chart upgrade brought it back to its `replicaCount` (2) right after the chart phase, so it was running during the Kubernetes version bump. At the end it restores the replicas it found at start (2 when it was already at 0, left by an aborted run) instead of a fixed 2
* [PLT-5163] `upgrade-provisioner.py` (Azure): the orphaned control-plane `Node`/etcd member check also runs while waiting for the worker MachineDeployments. The KubeadmControlPlane can finish its rollout before an orphaned control-plane `Node` is confirmed; Azure then reuses its IP for a new control-plane node, calico-node there stops with "is already using the IPv4 address" and the worker rollout hangs
* [PLT-5116] `upgrade-provisioner.py` (EKS): before the upgrade, ensure the `aws-node-annotate-pod-ip` ClusterRole and ClusterRoleBinding that `create cluster` applies since 0.17.0-0.6.0. Clusters created with earlier versions only had the `patch` permission on pods inside the `aws-node` ClusterRole, which the vpc-cni addon rewrites without it when the Kubernetes version bump re-applies it; once CAPA sets `ANNOTATE_POD_IP` again, new pods get no IP address. The step also runs on a relaunch. Drop the unused `patch_clusterrole_aws_node`
* [PLT-5116] `upgrade-provisioner.py` (EKS): at the end of the upgrade, after restoring cluster-autoscaler, when `KeosCluster.spec.control_plane.aws.mp_role_name` is unset and the IAM role `eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io` (created by `clusterawsadm bootstrap iam create-cloudformation-stack`) exists, set it, so cluster-operator assigns that role to every `AWSManagedMachinePool`. The script first waits for the `KeosCluster` to be ready and `Provisioned`, since its webhook rejects updates before that. The deploy identity needs `iam:GetRole` to find the role. If the role is missing or not readable, the wait times out or the patch fails, it warns with the command to set it later and continues
* [PLT-5116] `ecr_pull_through.py`: after enabling the flag in the `KeosCluster`, set `docker_registry.ecr_pull_through_cache_enabled: true` in `keos.yaml` (mounted at `/upgrade/keos.yaml`), keeping a copy in the backup that `--restore` puts back. If it cannot (file not mounted or not writable) it prints the error and the manual step, and the final line reports that `keos.yaml` was not updated. The keos CR in `keos-ops` is not changed: the script reminds to set the same value there (`kubectl edit keos.keos.stratio.com keos -n keos-ops`), since keos-installer requires both to match
* [PLT-5163] `upgrade-provisioner.py --dry-run`: with the cluster-operator `HelmRelease` left suspended by an interrupted run, the dry-run skips both cluster-operator Ready waits. It cannot resume that suspend, and a suspended `HelmRelease` never gets Ready, so the dry-run failed with "not Ready" while the real run resumes it
* [PLT-5180] `upgrade-provisioner.py`: before the flux2 upgrade, create the ServiceAccount `kustomize-controller` when it is missing (clusters without a
  kustomize-controller Deployment): the chart's pre-upgrade `flux migrate` Job runs with it. It is removed once flux2 is healthy, unless a kustomize-controller Deployment uses it
* [PLT-5180] `upgrade-provisioner.py --dry-run`: the KEOSCluster webhooks restore only reports what it would do. The real restore is skipped in dry-run,
  so its existence check failed on a cluster whose webhooks an interrupted run had removed
* [PLT-5163] `upgrade-provisioner.py`: upgrade flux2 before the other charts, since every other `HelmRelease` needs a working helm-controller. The Flux CRDs are not applied beforehand: the flux2 chart's pre-upgrade `flux migrate` hook migrates the stored Flux objects first
* [PLT-5130] `upgrade-provisioner.py` (GKE): activate the service account from the loose fields `keos-installer` writes to `secrets.yml` (`client_email`, `private_key`, `private_key_id`, ...). It was only activated when `secrets.gcp.credentials` carried a `service_account_key`, so with the usual `secrets.yml` gcloud kept the VM default account, the script still printed `Configuring GCP gcloud credentials OK` and, on a VM without the `cloud-platform` scope, the kubeconfig refresh failed with `403 insufficient authentication scopes`. It now fails when `secrets.yml` has no usable service account, or when the active account is not the one in `secrets.yml`
* [PLT-5023] `DEPENDENCIES` and `docs/images/commons/imagenes-kind.txt` pin the `cloud-provisioner` image to the next milestone, 0.10.0-m.7 (they were left on 0.10.0-m.2)
* `upgrade-provisioner.py` (GKE): `--node-convergence-timeout` now applies to the node pool wait. A second, older copy of that wait (90 minutes in total, without restarting on progress) overrode it, so on GKE the flag had no effect and a node pool rollout still advancing aborted after 90 minutes. Also drop an identical duplicate of the `KeosCluster` settle wait
* [PLT-4990] Bump Flux to chart 2.18.4 (flux v2.8.8: flux-cli v2.8.8, helm-controller v1.5.5, kustomize-controller v1.8.5, source-controller v1.8.5) on every provider and minor, reverting the PLT-4916 decision to stay on 2.17.2 together with keos-installer (Stratio/keos-installer#3603), which manages the same `flux` release in `kube-system`: the chart's pre-upgrade `flux migrate` hook (`crds.migration.enabled`) now migrates the objects still stored as `v2beta2`/`v1beta2` (PLT-4306) and the CRDs' `storedVersions` before the new CRDs are applied. `upgrade-provisioner.py` pins the four tags and enables the hook on the values it reads back with `helm get values`, which would otherwise keep the v2.7.5 images. Flux v2.8 declares support for Kubernetes 1.33–1.35 (v2.7: 1.32–1.34)
* [PLT-5023] tigera-operator no longer tolerates cordoned nodes: its tolerations are the bootstrap set of projectcalico/calico#14027 instead of the chart's blanket `NoSchedule`/`NoExecute` default, which let the scheduler put the evicted pod back on the node being drained, so a Cluster API drain (Azure VMs control-plane rollout) could loop forever. `create cluster` renders the new list for every supported Kubernetes minor (1.35, 1.36, 1.37), and `upgrade-provisioner.py` replaces the old default on existing clusters (tolerations customised in the override ConfigMap are kept)
* [PLT-4916] Generate the bootstrap kubeadm config with `kubeadm.k8s.io/v1beta4` from Kubernetes v1.36.0 on (`v1beta3` below, as upstream kind): the `kindest/node` v1.37.0 bootstrap image ships kubeadm v1.37, which no longer accepts `v1beta3`, so `create cluster` failed at `kubeadm init` on every provider
* [PLT-4916] `upgrade-providers.py` puts back each provider Deployment's `priorityClassName` (`system-node-critical` from `create cluster`) after `clusterctl upgrade` recreates it without one, and checks it in the final verification
* [PLT-4916] `upgrade-providers.py` installs cluster-operator `0.8.0-m.2` by default (was `0.8.0-m.1`, not in `DEPENDENCIES` nor in the 15.2 universe, so a private registry would not have it) and reports version `0.10.0`, like `upgrade-provisioner.py`
* [PLT-4916] Keep Flux on chart 2.17.2 (flux v2.7.5: helm-controller v1.4.5, kustomize-controller v1.7.3, source-controller v1.7.4) on 1.36 and 1.37, as on 1.35: chart 2.18+ stops serving `v2beta2`/`v1beta2`, which clusters coming from keos-installer 1.2 still have stored (PLT-4306), and keos-installer manages the same `flux` release in `kube-system` and keeps the 2.17.2 line in its 1.37 work (Stratio/keos-installer#3591); Flux v2.7 only declares support for Kubernetes 1.32–1.34
* [PLT-4916] Latest versions compatible with 1.36/1.37 (checked against `kubernetes/kubernetes` `build/dependencies.yaml` at v1.36.5 and v1.37.1): bootstrap `kindest/node` v1.35.8 → v1.37.0 (pinned by digest, kind v0.33.0; CoreDNS v1.14.6, etcd 3.7.0-0); `aws-load-balancer-controller` chart and image 3.4.0 → 3.4.3; `azuredisk-csi-driver` 1.34.5 → 1.36.0 (includes the CVE-2026-81870 dependency fix, csi-resizer v2.2.1); `kubectl` 1.36.5 → 1.37.1 in the upgrade image; `DEPENDENCIES` EKS add-ons on their 1.37 versions (coredns v1.14.6-eksbuild.4, kube-proxy v1.37.0-eksbuild.4, vpc-cni v1.21.2-eksbuild.2, aws-ebs-csi-driver v1.66.0-eksbuild.1); `DEPENDENCIES`/`docs/images` bootstrap image `cloud-provisioner` 0.9.5 → 0.10.0-m.2 (next milestone, like `cluster-operator` 0.8.0-m.2); `docs/images` azurefile list now has the csi-snapshotter/snapshot-controller v8.5.0 its 1.35.7 chart deploys (it listed v8.6.0, also in 0.9.X)
* [PLT-4916] Support Kubernetes 1.35, 1.36 and 1.37 on every provider: per-minor charts and templates for 1.36 and 1.37 (Calico v3.33.0 with tigera-operator v1.44.0 on every minor — its images are now `calico/calico`, `node`, `third-party-cni-plugins` and `whisker` —, Azure cloud-controller-manager v1.36.6 and v1.37.0 with chart 1.36.0, GKE CoreDNS v1.14.2 (1.36) and v1.14.6 (1.37), the kubeadm defaults keos-installer uses, cluster-autoscaler v1.36.1), Helm v3.22.0 in the bootstrap image and `kubectl` 1.36.5 in the upgrade image; `DEPENDENCIES`/`docs/images` bump `cluster-operator` to 0.8.0-m.2
* [PLT-4916] `upgrade-provisioner.py` is split into the `upgrade_lib` package (pure move, then the 0.10 changes). It now upgrades 0.9.X clusters already moved to Cluster API v1.13.6 by `upgrade-providers.py`: it refuses to run unless CAPI core is at least v1.13.0 and every provider is at its exact target version, so it never runs `clusterctl`; the target minor is 1.37 on EKS and Azure VMs and 1.36 on GKE, where Google offers 1.37 only in the RAPID channel (EKS in a single patch that CAPA applies one minor at a time; Azure VMs and GKE step one minor at a time, Azure to the exact patch of each minor's node image); the pod health check after each chart upgrade now also finds the Flux controllers and the Azure cloud-controller-manager/cloud-node-manager pods; it backs up the CAPI objects with `clusterctl` v1.13.6 (the image's default v1.10.10 rejects a v1beta2 management cluster), renders `HelmRepository`/`HelmRelease` with `source.toolkit.fluxcd.io/v1` and `helm.toolkit.fluxcd.io/v2`, and reads `KubeadmControlPlane`/`MachineDeployment` status through `v1beta2` (`Available` condition, `upToDateReplicas`); a chart whose new `HelmRelease` is never applied gets its previous default values back, EKS waits for every nodegroup and node to reach the target minor, and Azure VMs re-pin the cloud-controller-manager/cloud-node-manager to the new minor after the bump; on Azure VMs it refuses to start below Kubernetes 1.35 (each minor step needs its node image version), before touching any chart
* [PLT-4916] Bootstrap kubeadm config in v1beta4 from Kubernetes v1.36.0 on (#998)
* [PLT-4935] Add `docs/bastion-vms/`: how to create and manage the per-provider deployment VMs (EKS, Azure, GKE) used to run `create cluster` off the laptop, with their scripts — VM lifecycle, per-person SSH access, persistent `/deployments` volume, asdf tool versions and after-hours auto-stop that skips running bootstraps (Azure deallocates)
* [PLT-4852] New `upgrade-providers.py` (upgrade image): moves a 0.9 cluster from Cluster API v1.10.10 to v1.13.6 (`v1beta2`) without changing its Kubernetes version — core and kubeadm providers, CAPA v2.13.0 on EKS, the rebased CAPG fork on GKE, CAPZ v1.26.1 on Azure VMs (one step from v1.21.3, labelling the ASO CRDs first), then the `v1beta2` cluster-operator; backups, dry-run, content diff before/after and controlled recovery
* [PLT-4852] Install Cluster API v1.13.6, CAPA v2.13.0 and CAPZ v1.26.1 (bundled ASO v2.18.0, `clusterctl` v1.13.6); the worker `MachineHealthCheck` is written as `cluster.x-k8s.io/v1beta2`
* [PLT-4852] GKE: install the rebased CAPG fork `1.13.1-0.1.0-M2`; `upgrade-providers.py` targets it (its manifests are now in the upgrade image), records it in the `ClusterConfig` and defaults to cluster-operator `0.8.0-m.1`
* [PLT-4867] Bump `cert-manager` chart and images v1.21.1 → v1.21.2 and the Azure `cloud-controller-manager`/`cloud-node-manager` image v1.35.8 → v1.35.9 (Go dependency CVEs); upgrade image: `yq` v4.45.1 → v4.53.6, `helm` 4.2.4 → 4.3.0, `apt-get upgrade` of the base packages; bump CAPG to 1.6.1-0.4.2 (grpc CVE, OpenSSL rebuild); bump the version constants in `upgrade-provisioner.py` (`__version__`/`CLOUD_PROVISIONER` 0.9.4 → 0.9.5, `CAPG`, `CLUSTER_OPERATOR` and its `common_charts` entry 0.7.3 → 0.7.4) and `DEPENDENCIES`/`docs/images` `cloud-provisioner` to 0.9.5, `cluster-operator` image and chart to 0.7.4 (Stratio/cluster-operator#351) and `cluster-autoscaler` image to `v1.35.2` (see Stratio/kind#981)
* [PLT-4896] Upgrade docs (GKE): document the CAPG reconciliation loop caused by GKE's automatic node pool labels as a pre-upgrade check and known issue of the 0.7.x → 0.9.x route, link it from the upgrade requirements and from the `UPGRADE_NODES` note, and add the `GCPManagedMachinePool` workaround for clusters created with 0.7.x
* [PLT-4793] Document the post-install and post-upgrade override of the cluster-autoscaler image to Stratio's `v1.35.2` build (MachinePool scale-down fix, kubernetes/autoscaler#9693) on EKS clusters with MachinePool groups
* [PLT-4865] Upgrade docs: describe the GKE `k8s_version` bump as the script now runs it (one minor at a time, waiting on the control plane, every node pool and node, and the `KeosCluster`), add GKE monitoring and pre-checks, and document `--control-plane-timeout` and `--node-convergence-timeout`
* [PLT-4888] Bump the version constants in `upgrade-provisioner.py`: `__version__`/`CLOUD_PROVISIONER` 0.9.3 → 0.9.4 and `DEPENDENCIES`: cloud-provisioner: 0.9.4
* [PLT-4854] `upgrade-provisioner.py`: new `--control-plane-timeout` and `--node-convergence-timeout` flags (both default to 90 minutes, unchanged). The node timeout now counts minutes without progress instead of total minutes: it restarts every time another node or GKE node pool reaches the target version, so a large cluster no longer aborts while its rollout is still advancing, and a stalled rollout still aborts after the same 90 minutes
* [PLT-4666] Fix the GKE k8s_version bump: GAR helm login, resolve a valid GKE patch version per minor, step the control plane one minor at a time, wait for node pool/kubelet convergence and for KeosCluster to settle before each step
* [PLT-4792] `--node-image-map` validation now mirrors the `KeosCluster` webhook's `isNodeImage` regex exactly, rejecting an Azure Compute Gallery (SIG) resource ID that previously slipped through and could get persisted once the webhook was restored after a `k8s_version` bump
* [PLT-4792] Azure `k8s_version` bump: clean up a control-plane etcd member or `Node` object left behind when cluster-api's `Machine` controller silently skips its cleanup on delete, before it blocks the next replacement `Machine` from joining
* [PLT-4792] That cleanup now matches cluster-api's own safety rules before removing anything: candidates are matched by `Node` name rather than `Machine` name, must hold the same state for 10 minutes straight (an etcd member mid-join is otherwise indistinguishable from a leaked one), are removed one per pass, and are left alone when too few etcd members or control-plane `Node`s remain or when the `Node` is still `Ready`
* [PLT-4792] A dry-run now reports the Helm repository typed at the interactive prompt, instead of the one still recorded in the `KeosCluster` it deliberately does not patch in dry-run
* [PLT-4769] Add an upgrade planning index (`operations-manual/upgrade-overview.adoc`) and, below it, the fact sheet for the 0.7.x to 0.9.x upgrade (`operations-manual/upgrade-overview/from-0-7-x-to-0-9-x.adoc`), covering scope, outage, phases, per-provider differences, point of no return, data, rollback and post-upgrade checks
* [PLT-4795] `ExecuteCommand` now retries on transient `etcdserver` timeouts (`etcdserver:.*timed out`, `etcdserver: leader changed`) — a newly joined control-plane etcd member's raft catch-up window could abort `create cluster` at a later step (e.g. the CSI install) with `etcdserver: request timed out`, which the previous retry conditions never matched
* [PLT-4792] Retry create cluster commands on transient etcd timeouts
* [PLT-5022] Installation docs (Azure VMs): document the extra permissions the deployment user needs to run the Stratio KEOS external-dns prerequisite — new `stratio-azure-keos-dns-role.json` attachment (public and private DNS zones, private zone link to the VNet and role assignments, with their deletes), which complements the deployment user role, and the Microsoft Graph `Application.ReadWrite.OwnedBy` application permission granted by an Entra ID administrator

## 0.9.3 (2026-09-11)

* [PLT-4667] Update upgrade documentation for cloud-provisioner 0.9
* [Clouds] Sync `DEPENDENCIES` and `docs/images` with the versions pinned in code: EKS addons `aws-ebs-csi-driver` v1.64.0-eksbuild.1, `coredns` v1.13.2-eksbuild.11 and `kube-proxy` v1.35.3-eksbuild.18; `helm` v3.19.0; `aws-load-balancer-controller` image v3.4.0; `cluster-operator` image and chart 0.7.2
* Bump the version constants in `upgrade-provisioner.py`: `__version__`/`CLOUD_PROVISIONER` 0.9.1 → 0.9.2, `CLUSTER_OPERATOR` (and its `common_charts` entry) 0.7.1 → 0.7.2
* [PLT-4760] Fix `apply_chart_crds` ignoring `--dry-run`: the chart pull/login still runs (read-only), but the CRD `kubectl apply` is now skipped with an explicit `DRY-RUN (would apply N CRD file(s))` message instead of silently reporting a false `OK` via `run_command`'s implicit mutating-keyword filter
* [PLT-4759] Fix `apply_chart_crds` failing with 401 Unauthorized when pulling chart CRDs from a `generic` Helm repository with `auth_required: true`; `repo_username`/`repo_password` are now propagated to the `helm pull` command
* [PLT-4766] Stop the upgrade from deploying Calico Whisker and Goldmane; force both from `calico.observability_enabled` (default `false`) instead of inheriting the chart's `true` default
* [PLT-4751] Bump `kindest/local-path-provisioner` v20250214-acbabc1a → v20260820-69b56db7 in `pkg/build/nodeimage/const_storage.go`; sync `docs/images/commons/imagenes-kind.txt`
* [PLT-4444] Vulnerabilidades Clouds 15.1
* Bump `DEPENDENCIES`: `kind.cloud-provisioner` 0.17.0-0.8.0 → 0.9.1, `charts.cluster-operator` 0.5.2 → 0.7.1; sync `docs/images/commons/imagenes-kind.txt` to match
* Fix the node image tag resolving to the release candidate image (e.g. `cloud-provisioner:0.9.0-rc.1` instead of `:0.9.0`) on promoted release binaries; the prerelease-stripping regex only covered the retired `-<githash>` format and not the current `-rc.N` one
* Add `security.aws.nodegroup_extra_policy_arn` to attach a customer-managed IAM policy ARN to the `eks-nodegroup` role when `create_iam: true` (e.g. for ECR pull-through cache permissions, which that role can't receive as an inline statement)
* [PLT-4665] Update Azure upgrade procedure
* [PLT-4444] Fix cloud-provisioner stack vulnerabilities
* [PLT-4265] Auto-fix stale `ENIConfig` security groups in `upgrade-provisioner.py` pre-flight checks (PLT-4509 regression on clusters upgraded from before the fix); add `--restore` to `ecr_pull_through.py`; replace `migrate-workers-to-machinepool.py` with the simpler, read-only `activate-capa-machinepool-features.py`

## Previous development

### Branched to branch-0.9 (2026-08-13)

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
* [Fix]  Azure image to version V2, GKE coredns version to 1.11.3, Add whisker and goldmane images to list
* [PLT-3877] -  cloud-provisioner upgrade,  update cluster-operator version
* [PLT-3877] -  [Azure/EKS/GKE] Cloud-Provisioner upgrade
* [PLT-3691] -  [Fix] Flux2 chart upgrading provisioner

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
