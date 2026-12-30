#!/usr/bin/env python3
# -*- coding: utf-8 -*-

##############################################################
# Author: Stratio Clouds <clouds-integration@stratio.com>    #
# Supported provisioner versions: 0.7.X                      #
# Supported cloud providers:                                 #
#   - EKS                                                    #
#   - Azure VMs                                              #
#   - GKE                                                    #
##############################################################

__version__ = "0.9.12"

import argparse
import os
import sys
import json
import subprocess
import shlex
import yaml
import base64
import logging
import re
import zlib
import time
from datetime import datetime
from ansible_vault import Vault
from jinja2 import Template, Environment, FileSystemLoader
from ruamel.yaml import YAML
from io import StringIO
from urllib.parse import urlparse

# Force line buffering so log lines stay in execution order (e.g. when piped to a file).
sys.stdout.reconfigure(line_buffering=True)

# NOTE: plain semver since 0.9.0, no legacy "0.17.0-0.X" prefix.
CLOUD_PROVISIONER = "0.9.12"
# Must match a minor in keoscluster_webhook.go:61 k8sVersionSupported (bare "major.minor", no "v").
# CR patch digit is always ".0" when patching — EKS/GKE ignore it, not an exact release pin.
K8S_VERSION = "1.35"

# Azure only: exact version each minor step is patched to, the one of the control plane; must match that minor's image in --node-image-map
AZURE_K8S_VERSION_BY_MINOR = {"1.33": "v1.33.13", "1.34": "v1.34.13", "1.35": "v1.35.12"}
CLUSTER_OPERATOR = "0.7.8"

# Flux's own default (5m) is too short for a DaemonSet rollout (maxUnavailable=1) — a
# fixed value doesn't scale with node count either (verified live 2026-08-25), so
# compute_helm_release_timeout() below replaces this constant; kept as fallback only.
HELM_RELEASE_TIMEOUT_FALLBACK = "15m"

# In --dry-run, mutating calls are intercepted by run_command() and never change cluster state, so these checks still run for real against current live state but with a shrunk timeout/poll budget instead of waiting on a condition that cannot change.
DRY_RUN_HELM_RELEASE_TIMEOUT = "30s"
DRY_RUN_POD_HEALTH_TIMEOUT_SECONDS = 30
DRY_RUN_CLUSTER_OPERATOR_WAIT_TIMEOUT = "30s"
DRY_RUN_KEOSCLUSTER_READY_TIMEOUT_SECONDS = 30

_helm_release_timeout_cache = None

def compute_helm_release_timeout():
    '''Scale the Flux HelmRelease timeout with the real, current node count (workers + CP).'''
    global _helm_release_timeout_cache
    if _helm_release_timeout_cache is not None:
        return _helm_release_timeout_cache
    if config["dry_run"]:
        _helm_release_timeout_cache = DRY_RUN_HELM_RELEASE_TIMEOUT
        return _helm_release_timeout_cache
    nodes_output, _ = run_command(f"{kubectl} get nodes --no-headers", allow_errors=True)
    node_count = len(nodes_output.strip().splitlines()) if nodes_output else 0
    if not node_count:
        _helm_release_timeout_cache = HELM_RELEASE_TIMEOUT_FALLBACK
    else:
        minutes = max(15, 5 + node_count * 2)
        _helm_release_timeout_cache = f"{minutes}m"
    return _helm_release_timeout_cache
CLUSTER_OPERATOR_UPGRADE_SUPPORT = "0.5.X"

# Cushion after each minor step converges — CP churn can trigger transient
# leader-election loss in keoscluster-controller-manager mid-step.
STEP_SETTLE_SECONDS = 90

# Azure only: how long to wait before the first orphan-resource check (avoids racing a
# legitimately in-progress new CP replica that hasn't registered yet) and how often to
# repeat it inside wait_for_capi_kcp_version's 10s polling loop (PLT-4792).
CP_ORPHAN_CHECK_GRACE_SECONDS = 300
CP_ORPHAN_CHECK_INTERVAL_SECONDS = 60
# A mid-join etcd member is indistinguishable from a leaked one except by how long it stays that
# way (cluster-api#14197), so a candidate must hold the same state across this whole window.
CP_ORPHAN_CONFIRM_SECONDS = 600
CLOUD_PROVISIONER_LAST_PREVIOUS_RELEASE = "0.7.X"

CLUSTERCTL = "v1.10.10"

CAPI = "v1.10.10"
CAPI_KUBEADM_BOOTSTRAP = "v1.10.10"
CAPI_KUBEADM_CONTROL_PLANE = "v1.10.10"
CAPA = "v2.9.3"
CAPG = "1.6.1-0.4.4"
CAPZ = "v1.21.3"

TIGERA_OPERATOR_CALICOCTL_VERSION = "v3.31.7"
TIGERA_OPERATOR_CONTROLLER_VERSION = "v1.40.15"

# Bootstrap set of projectcalico/calico#14027: the chart's blanket default also tolerates the cordon taint (PLT-5023).
TIGERA_OPERATOR_TOLERATIONS = [
    {"key": "CriticalAddonsOnly", "operator": "Exists"},
    {"key": "node-role.kubernetes.io/master", "operator": "Exists", "effect": "NoSchedule"},
    {"key": "node-role.kubernetes.io/control-plane", "operator": "Exists", "effect": "NoSchedule"},
    {"key": "node.kubernetes.io/not-ready", "operator": "Exists", "effect": "NoSchedule"},
    {"key": "node.kubernetes.io/network-unavailable", "operator": "Exists", "effect": "NoSchedule"},
    {"key": "node.cloudprovider.kubernetes.io/uninitialized", "operator": "Exists", "effect": "NoSchedule"},
]

TIGERA_OPERATOR_LEGACY_TOLERATIONS = [
    {"effect": "NoExecute", "operator": "Exists"},
    {"effect": "NoSchedule", "operator": "Exists"},
]

# Upstream cluster-autoscaler of the target minor, as create cluster 1.35 (v1.35.3 carries kubernetes/autoscaler#9693,
# the AWSManagedMachinePool scale-down fix). Private registry: "<keos_registry>/autoscaling/cluster-autoscaler", under the k8s/ prefix with ECR pull-through.
CLUSTER_AUTOSCALER_VERSION = "v1.35.3"
CLUSTER_AUTOSCALER_REPOSITORY = "autoscaling/cluster-autoscaler"

# EKS only: the nodegroup role clusterawsadm creates (CAPA v2.9.3 DefaultEKSNodegroupRole).
EKS_NODEGROUP_ROLE = "eks-nodegroup.cluster-api-provider-aws.sigs.k8s.io"
# EKS only: the clusterawsadm role of MachineDeployment nodes (iamInstanceProfile of every AWSMachineTemplate).
EKS_NODES_ROLE = "nodes.cluster-api-provider-aws.sigs.k8s.io"

# EKS only: second cluster-autoscaler, cloudProvider aws, for MachinePools; the clusterapi one keeps the MachineDeployments.
CLUSTER_AUTOSCALER_AWS_RELEASE = "cluster-autoscaler-aws"
# Deployment name of create cluster's CA aws (release cluster-autoscaler, chart default fullname), so both paths share it.
CLUSTER_AUTOSCALER_AWS_DEPLOYMENT = "cluster-autoscaler-aws-cluster-autoscaler"
# Its own status ConfigMap: the default cluster-autoscaler-status belongs to the clusterapi CA.
CLUSTER_AUTOSCALER_AWS_STATUS_CONFIGMAP = "cluster-autoscaler-aws-status"
# Same name and document as create cluster (createworker/aws.go clusterAutoscalerPolicyName/clusterAutoscalerPolicyDocument).
CLUSTER_AUTOSCALER_AWS_POLICY_NAME = "cluster-autoscaler.cluster-api-provider-aws.sigs.k8s.io"
CLUSTER_AUTOSCALER_AWS_POLICY_DOCUMENT = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["autoscaling:DescribeAutoScalingGroups","autoscaling:DescribeAutoScalingInstances","autoscaling:DescribeLaunchConfigurations","autoscaling:DescribeScalingActivities","ec2:DescribeImages","ec2:DescribeInstanceTypes","ec2:DescribeLaunchTemplateVersions","ec2:GetInstanceTypesFromInstanceRequirements","eks:DescribeNodegroup"],"Resource":["*"]},{"Effect":"Allow","Action":["autoscaling:SetDesiredCapacity","autoscaling:TerminateInstanceInAutoScalingGroup"],"Resource":["*"],"Condition":{"Null":{"aws:ResourceTag/k8s.io/cluster-autoscaler/enabled":"false"}}}]}'
# create cluster file createworker/files/aws/allow-egress-imds_gnetpol.yaml; the CA aws reads its node role credentials from IMDS.
IMDS_ALLOW_GNP = "allow-traffic-to-aws-imds"
IMDS_DENY_GNP = "deny-all-traffic-to-aws-imds"
IMDS_ALLOW_CLUSTER_AUTOSCALER_AWS_SELECTOR = "app.kubernetes.io/name == 'aws-cluster-autoscaler'"
# create cluster file createworker/files/gcp/allow-egress-imds_gnetpol.yaml; GKE's event-exporter (logging on) reads the project id from IMDS.
GCP_IMDS_ALLOW_GNP = "allow-traffic-to-gcp-imds-capg"
GCP_IMDS_DENY_GNP = "deny-all-traffic-to-gcp-imds"
GCP_IMDS_ALLOW_EVENT_EXPORTER_SELECTOR = "k8s-app == 'event-exporter'"

# EKS only: same Role/RoleBinding as create cluster (templates/common/autoscaler_rbac.tmpl); clusters created before MachinePool support lack awsmanagedmachinepools.
CLUSTER_AUTOSCALER_EKS_RBAC = """---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  labels:
    app.kubernetes.io/name: clusterapi-cluster-autoscaler
  name: cluster-autoscaler-clusterapi-cluster-autoscaler
  namespace: cluster-<CLUSTER_NAME>
rules:
  - apiGroups:
    - infrastructure.cluster.x-k8s.io
    resources:
    - awsmanagedmachinepools
    - awsmachinetemplates
    verbs:
    - get
    - list
    - watch
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  labels:
    app.kubernetes.io/name: clusterapi-cluster-autoscaler
  name: cluster-autoscaler-clusterapi-cluster-autoscaler
  namespace: cluster-<CLUSTER_NAME>
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: cluster-autoscaler-clusterapi-cluster-autoscaler
subjects:
- kind: ServiceAccount
  name: cluster-autoscaler-clusterapi-cluster-autoscaler
  namespace: kube-system"""

# Image hosts create cluster replaces with the keos registry in private mode (templates/*/<minor>/*-helm-values.tmpl).
PUBLIC_IMAGE_REGISTRIES = {"quay.io", "docker.io", "registry.k8s.io", "ghcr.io", "public.ecr.aws", "mcr.microsoft.com"}
# A previous keos registry in another account/region/project (ECR, ACR, GAR, GCR).
PRIVATE_IMAGE_REGISTRY_PATTERNS = (".dkr.ecr.", ".azurecr.io", "-docker.pkg.dev")
GCR_IMAGE_REGISTRIES = {"gcr.io", "eu.gcr.io", "us.gcr.io", "asia.gcr.io"}
# Registries owned by the cloud provider (EKS add-on images), never moved.
PROVIDER_OWNED_IMAGE_REGISTRIES = ("602401143452.dkr.ecr.",)

# AWS only: same manifest as create cluster (pkg/cluster/internal/create/actions/createworker/files/aws/aws-node_rbac.yaml).
AWS_NODE_ANNOTATE_POD_IP_RBAC = """---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  labels:
    app.kubernetes.io/name: aws-node
    k8s-app: aws-node
  name: aws-node-annotate-pod-ip
rules:
- apiGroups:
  - ""
  resources:
  - pods
  verbs:
  - patch
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  labels:
    k8s-app: aws-node
  name: aws-node-annotate-pod-ip
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: ClusterRole
  name: aws-node-annotate-pod-ip
subjects:
- kind: ServiceAccount
  name: aws-node
  namespace: kube-system"""

# Azure only: cloud-provider-azure's own per-minor image table can reference an
# unpublished CCM tag (found live 2026-08-20: k8s 1.32 -> v1.32.16, missing everywhere).
# Mirrors templates/azure/<minor>/cloud-provider-azure-helm-values.tmpl instead.
CLOUD_PROVIDER_AZURE_CCM_VERSION_BY_MINOR = {
    "1.32": "v1.34.2",
    "1.34": "v1.34.2",
    "1.35": "v1.35.9",
}

# flux2 chart 2.17.2 controller tags, as create cluster sets them (templates/common/<minor>/flux2-helm-values.tmpl).
# Azure only: azurefile-csi-driver 1.35.11 images, as create cluster pins them (templates/azure/35/azurefile-csi-driver-helm-values.tmpl);
# release-1.35 publishes chart 1.35.11 twice with different defaults, so the tags cannot be left to the chart.
AZUREFILE_CSI_DRIVER_IMAGES = {
    ("image", "azurefile"): ("/oss/v2/kubernetes-csi/azurefile-csi", "v1.35.11"),
    ("image", "csiProvisioner"): ("/oss/v2/kubernetes-csi/csi-provisioner", "v6.4.0"),
    ("image", "csiResizer"): ("/oss/v2/kubernetes-csi/csi-resizer", "v2.3.0"),
    ("image", "livenessProbe"): ("/oss/v2/kubernetes-csi/livenessprobe", "v2.20.0"),
    ("image", "nodeDriverRegistrar"): ("/oss/v2/kubernetes-csi/csi-node-driver-registrar", "v2.18.0"),
    ("snapshot", "image", "csiSnapshotter"): ("/oss/v2/kubernetes-csi/csi-snapshotter", "v8.7.0"),
    ("snapshot", "image", "csiSnapshotController"): ("/oss/v2/kubernetes-csi/snapshot-controller", "v8.7.0"),
}

# Azure only: azuredisk-csi-driver 1.36.3 sidecars, as create cluster pins them (templates/azure/35/azuredisk-csi-driver-helm-values.tmpl);
# the other images stay on the chart defaults.
AZUREDISK_CSI_DRIVER_IMAGES = {
    ("image", "csiProvisioner"): ("/oss/v2/kubernetes-csi/csi-provisioner", "v6.4.1"),
    ("image", "csiAttacher"): ("/oss/v2/kubernetes-csi/csi-attacher", "v4.13.1"),
    ("image", "csiResizer"): ("/oss/v2/kubernetes-csi/csi-resizer", "v2.3.1"),
    ("snapshot", "image", "csiSnapshotter"): ("/oss/v2/kubernetes-csi/csi-snapshotter", "v8.7.1"),
}

FLUX_IMAGE_TAGS = {
    "cli": "v2.7.5",
    "helmController": "v1.4.5",
    "kustomizeController": "v1.7.3",
    "sourceController": "v1.7.4",
}

common_charts = {
    "cert-manager": {
        "version": "v1.21.2",
        "namespace": "cert-manager",
        "repo": "https://charts.jetstack.io"
    },
    "cluster-autoscaler": {
        "version": "9.59.0",
        "namespace": "kube-system",
        "repo": "https://kubernetes.github.io/autoscaler"
    },
    "cluster-operator": {
        "version": CLUSTER_OPERATOR,
        "namespace": "kube-system",
        "repo": ""
    },
    "flux2": {
        "version": "2.17.2",
        "namespace": "kube-system",
        "repo": "https://fluxcd-community.github.io/helm-charts",
        "release_name": "flux"
    },
    "tigera-operator": {
        "version": "v3.31.7",
        "namespace": "tigera-operator",
        "repo": "https://docs.projectcalico.org/charts"
    }
}

aws_eks_charts = {
    "aws-load-balancer-controller": {
        "version": "3.8.0",
        "namespace": "kube-system",
        "repo": "https://aws.github.io/eks-charts"
    }
}

azure_vm_charts = {
    "azuredisk-csi-driver": {
        "version": "1.36.3",
        "namespace": "kube-system",
        "repo": "https://raw.githubusercontent.com/kubernetes-sigs/azuredisk-csi-driver/release-1.36/charts"
    },
    "azurefile-csi-driver": {
        "version": "1.35.11",
        "namespace": "kube-system",
        "repo": "https://raw.githubusercontent.com/kubernetes-sigs/azurefile-csi-driver/release-1.35/charts"
    },
    "cloud-provider-azure": {
        "version": "1.35.3",
        "namespace": "kube-system",
        "repo": "https://raw.githubusercontent.com/kubernetes-sigs/cloud-provider-azure/master/helm/repo"
    }
}

# List of GCP (CAPG) CRD names that require conversion webhook cleanup before clusterctl upgrade
CAPG_CRDS = [
    "gcpclusters.infrastructure.cluster.x-k8s.io",
    "gcpclustertemplates.infrastructure.cluster.x-k8s.io",
    "gcpmanagedclusters.infrastructure.cluster.x-k8s.io",
    "gcpmanagedcontrolplanes.infrastructure.cluster.x-k8s.io",
    "gcpmanagedmachinepools.infrastructure.cluster.x-k8s.io",
    "gcpmachines.infrastructure.cluster.x-k8s.io",
    "gcpmachinetemplates.infrastructure.cluster.x-k8s.io",
]

def patch_capg_crds_live():
    for crd in CAPG_CRDS:
        # Remove conversion webhook from CRD to avoid caBundle PEM errors during clusterctl upgrade.
        # Both patches are best-effort: if the conversion block doesn't exist the patch is a no-op.
        print(f"[INFO] Removing conversion webhook from {crd} (best-effort):", end=" ", flush=True)
        run_command(
            f"{kubectl} patch crd {crd} --type=json "
            "-p='[{\"op\":\"remove\",\"path\":\"/spec/conversion\"}]'",
            allow_errors=True
        )
        run_command(
            f"{kubectl} patch crd {crd} --type=merge "
            "-p='{\"spec\":{\"conversion\":{\"strategy\":\"None\"}}}'",
            allow_errors=True
        )
        print("OK (best-effort)")

# Set up Jinja2 environment to load templates from the templates directory
template_dir = './templates'
env = Environment(loader=FileSystemLoader(template_dir))

# Load Jinja2 templates for HelmRepository and HelmRelease manifests
helmrepository_template = env.get_template('helmrepository_template.yaml')
helmrelease_template = env.get_template('helmrelease_template.yaml')

def parse_args():
    parser = argparse.ArgumentParser(
        description='''This script upgrades cloud-provisioner from ''' + CLOUD_PROVISIONER_LAST_PREVIOUS_RELEASE + ''' to ''' + CLOUD_PROVISIONER +
                    ''' by upgrading mainly cluster-operator from ''' + CLUSTER_OPERATOR_UPGRADE_SUPPORT + ''' to ''' + CLUSTER_OPERATOR + ''' .
                        It requires kubectl, helm and jq binaries in $PATH.
                        A component (or all) must be selected for upgrading.
                        By default, the process will wait for confirmation for every component selected for upgrade.''',
                                    formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("-y", "--yes", action="store_true", help="Do not wait for confirmation between tasks")
    parser.add_argument("-k", "--kubeconfig", help="Set the kubeconfig file for kubectl commands, It can also be set using $KUBECONFIG variable", default="~/.kube/config")
    parser.add_argument("-p", "--vault-password", help="Set the vault password for decrypting secrets", required=True)
    parser.add_argument("-s", "--secrets", help="Set the secrets file for decrypting secrets", default="secrets.yml")
    parser.add_argument("--cluster-operator", help="Set the cluster-operator target version", default=CLUSTER_OPERATOR)
    parser.add_argument("--disable-backup", action="store_true", help="Disable backing up files before upgrading (enabled by default)")
    parser.add_argument("--disable-prepare-capsule", action="store_true", help="Disable preparing capsule for the upgrade process (enabled by default)")
    parser.add_argument("--dry-run", action="store_true", help="Do not upgrade components. This invalidates all other options")
    parser.add_argument("--private", action="store_true", help="Treats the Docker registry and the Helm repository as private")
    parser.add_argument("--ecr-pull-through", action="store_true", help="Force ECR pull-through cache mode regardless of KeosCluster spec")
    parser.add_argument("--skip-preflight-checks", action="store_true", help="Skip cluster health checks before upgrading (NOT recommended: an unhealthy cluster can make the upgrade worse, e.g. a partially-drained node or a CAPI controller stuck at 1 replica)")
    parser.add_argument("--k8s-version", help="Set the target k8s minor version to bump the cluster to (e.g. 1.35). Applied as a single patch to KeosCluster.spec.k8s_version — the KeosCluster webhook's +1-minor-per-patch limit is bypassed the same way the rest of this script already bypasses it for clusterctl", default=K8S_VERSION)
    parser.add_argument("--start-from-k8s-version", action="store_true", help="Skip the interactive Y/N confirmation before bumping k8s_version (the bump itself is still a single patch to --k8s-version, not a resume-from-intermediate-step mechanism)")
    parser.add_argument("--node-image-map", help='Azure only: JSON map of every intermediate minor to its VM image resource ID, e.g. \'{"1.33":"<id>","1.34":"<id>","1.35":"<id>"}\'. Required for a k8s_version bump on provider=azure — never hardcode a version-to-image table, the caller must supply the right image per minor')
    parser.add_argument("--control-plane-timeout", type=positive_minutes, default=90, help="Minutes to wait for the control plane to reach each target minor (EKS/GKE control plane, KubeadmControlPlane on Azure). Absolute limit per wait")
    parser.add_argument("--node-convergence-timeout", type=positive_minutes, default=90, help="Minutes the worker node rollout may go without progress (no further node or node pool reaching the target minor) before aborting. The limit restarts every time progress is made, so it does not depend on the number of nodes or node pools")
    args = parser.parse_args()
    return vars(args)

def positive_minutes(value):
    minutes = int(value)
    if minutes <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive number of minutes, got {value}")
    return minutes

def backup(backup_dir, namespace, cluster_name, dry_run):
    '''Backup CAPX cluster move files, capsule webhooks and CAPI/CAPX namespace secrets'''

    print("[INFO] Backing up files into directory " + backup_dir)
    # Backup CAPX files
    print("[INFO] Backing up CAPX files:", end =" ", flush=True)
    if dry_run:
        print("DRY-RUN")
    else:
        os.makedirs(backup_dir + "/" + namespace, exist_ok=True)
        command = "clusterctl --kubeconfig " + kubeconfig + " -n cluster-" + cluster_name + " move --to-directory " + backup_dir + "/" + namespace + " >/dev/null 2>&1"
        status, output = subprocess.getstatusoutput(command)
        if status != 0:
            print("FAILED")
            print("[ERROR] Backing up CAPX files failed:\n" + output)
            sys.exit(1)
        else:
            print("OK")
    # Backup capsule files
    print("[INFO] Backing up capsule files:", end =" ", flush=True)
    if not dry_run:
        os.makedirs(backup_dir + "/capsule", exist_ok=True)
        capsule_backed_up = False
        command = kubectl + " get mutatingwebhookconfigurations capsule-mutating-webhook-configuration"
        status, _ = subprocess.getstatusoutput(command)
        if status == 0:
            command = kubectl + " get mutatingwebhookconfigurations capsule-mutating-webhook-configuration -o yaml 2>/dev/null > " + backup_dir + "/capsule/capsule-mutating-webhook-configuration.yaml"
            status, output = subprocess.getstatusoutput(command)
            if status != 0:
                print("FAILED")
                print("[ERROR] Backing up capsule files failed:\n" + output)
                sys.exit(1)
            capsule_backed_up = True
        command = kubectl + " get validatingwebhookconfigurations capsule-validating-webhook-configuration"
        status, output = subprocess.getstatusoutput(command)
        if status == 0:
            command = kubectl + " get validatingwebhookconfigurations capsule-validating-webhook-configuration -o yaml 2>/dev/null > " + backup_dir + "/capsule/capsule-validating-webhook-configuration.yaml"
            status, output = subprocess.getstatusoutput(command)
            if status != 0:
                print("FAILED")
                print("[ERROR] Backing up capsule files failed:\n" + output)
                sys.exit(1)
            capsule_backed_up = True
        if capsule_backed_up:
            print("OK")
        else:
            print("SKIP")
    else:
        print("DRY-RUN")
    # Backup CAPI/CAPA/CAPZ/CAPG secrets
    capx_namespaces = [
        "capi-system",
        "capi-kubeadm-bootstrap-system",
        "capi-kubeadm-control-plane-system",
        "capa-system",
        "capz-system",
        "capg-system",
    ]
    print("[INFO] Backing up CAPX secrets:", end=" ", flush=True)
    if dry_run:
        print("DRY-RUN")
    else:
        capx_secrets_backed_up = False
        for ns in capx_namespaces:
            # Check if the namespace exists
            check_ns_cmd = kubectl + f" get namespace {ns} --ignore-not-found -o name"
            ns_status, ns_output = subprocess.getstatusoutput(check_ns_cmd)
            if ns_status != 0 or not ns_output.strip():
                continue
            # List secrets in the namespace
            list_cmd = kubectl + f" get secret -n {ns} -o name"
            list_status, list_output = subprocess.getstatusoutput(list_cmd)
            if list_status != 0 or not list_output.strip():
                continue
            ns_backup_dir = backup_dir + "/capx-secrets/" + ns
            os.makedirs(ns_backup_dir, exist_ok=True)
            for secret_ref in list_output.strip().splitlines():
                secret_name = secret_ref.split("/")[-1]
                out_file = ns_backup_dir + "/" + secret_name + ".yaml"
                dump_cmd = kubectl + f" get secret -n {ns} {secret_name} -o yaml 2>/dev/null > {out_file}"
                dump_status, dump_output = subprocess.getstatusoutput(dump_cmd)
                if dump_status != 0:
                    print("FAILED")
                    print(f"[ERROR] Backing up secret {ns}/{secret_name} failed:\n" + dump_output)
                    sys.exit(1)
                capx_secrets_backed_up = True
        if capx_secrets_backed_up:
            print("OK")
        else:
            print("SKIP")

def prepare_capsule(dry_run):
    '''Prepare capsule for the upgrade process'''

    print("[INFO] Preparing capsule-mutating-webhook-configuration for the upgrade process:", end =" ", flush=True)
    if not dry_run:
        command = kubectl + " get mutatingwebhookconfigurations capsule-mutating-webhook-configuration"
        status, output = subprocess.getstatusoutput(command)
        if status != 0:
            if "NotFound" in output:
                print("SKIP")
            else:
                print("FAILED")
                print("[ERROR] Preparing capsule-mutating-webhook-configuration failed:\n" + output)
                sys.exit(1)
        else:
            command = (kubectl + " get mutatingwebhookconfigurations capsule-mutating-webhook-configuration -o json | " +
                    '''jq -r '.webhooks[0].objectSelector |= {"matchExpressions":[{"key":"name","operator":"NotIn","values":["kube-system","tigera-operator","calico-system","cert-manager","capi-system","''' +
                    namespace + '''","capi-kubeadm-bootstrap-system","capi-kubeadm-control-plane-system"]},{"key":"kubernetes.io/metadata.name","operator":"NotIn","values":["kube-system","tigera-operator","calico-system","cert-manager","capi-system","''' +
                    namespace + '''","capi-kubeadm-bootstrap-system","capi-kubeadm-control-plane-system"]}]}' | ''' + kubectl + " apply -f -")
            execute_command(command, False)
    else:
        print("DRY-RUN")

    print("[INFO] Preparing capsule-validating-webhook-configuration for the upgrade process:", end =" ", flush=True)
    if not dry_run:
        command = kubectl + " get validatingwebhookconfigurations capsule-validating-webhook-configuration"
        status, output = subprocess.getstatusoutput(command)
        if status != 0:
            if "NotFound" in output:
                print("SKIP")
            else:
                print("FAILED")
                print("[ERROR] Preparing capsule-validating-webhook-configuration failed:\n" + output)
                sys.exit(1)
        else:
            command = (kubectl + " get validatingwebhookconfigurations capsule-validating-webhook-configuration -o json | " +
                    '''jq -r '.webhooks[] |= (select(.name == "namespaces.capsule.clastix.io").objectSelector |= ({"matchExpressions":[{"key":"name","operator":"NotIn","values":["''' +
                    namespace + '''","tigera-operator","calico-system"]},{"key":"kubernetes.io/metadata.name","operator":"NotIn","values":["''' +
                    namespace + '''","tigera-operator","calico-system"]}]}))' | ''' + kubectl + " apply -f -")
            execute_command(command, False)
    else:
        print("DRY-RUN")

def restore_capsule(dry_run):
    '''Restore capsule after the upgrade process'''

    print("[INFO] Restoring capsule-mutating-webhook-configuration:", end =" ", flush=True)
    if not dry_run:
        command = kubectl + " get mutatingwebhookconfigurations capsule-mutating-webhook-configuration"
        status, output = subprocess.getstatusoutput(command)
        if status != 0:
            if "NotFound" in output:
                print("SKIP")
            else:
                print("FAILED")
                print("[ERROR] Restoring capsule-mutating-webhook-configuration failed:\n" + output)
                sys.exit(1)
        else:
            command = (kubectl + " get mutatingwebhookconfigurations capsule-mutating-webhook-configuration -o json | " +
                    "jq -r '.webhooks[0].objectSelector |= {}' | " + kubectl + " apply -f -")
            execute_command(command, False)
    else:
        print("DRY-RUN")

    print("[INFO] Restoring capsule-validating-webhook-configuration:", end =" ", flush=True)
    if not dry_run:
        command = kubectl + " get validatingwebhookconfigurations capsule-validating-webhook-configuration"
        status, output = subprocess.getstatusoutput(command)
        if status != 0:
            if "NotFound" in output:
                print("SKIP")
            else:
                print("FAILED")
                print("[ERROR] Restoring capsule-validating-webhook-configuration failed:\n" + output)
                sys.exit(1)
        else:
            command = (kubectl + " get validatingwebhookconfigurations capsule-validating-webhook-configuration -o json | " +
                    """jq -r '.webhooks[] |= (select(.name == "namespaces.capsule.clastix.io").objectSelector |= {})' """ +
                    "| " + kubectl + " apply -f -")
            execute_command(command, False)
    else:
        print("DRY-RUN")

def ensure_cluster_autoscaler_eks_rbac(cluster_name, dry_run):
    '''Ensure the cluster-autoscaler Role that create cluster applies on EKS (templates/common/autoscaler_rbac.tmpl), with awsmanagedmachinepools'''

    print("[INFO] Ensuring cluster-autoscaler Role and RoleBinding for AWSManagedMachinePools:", end=" ", flush=True)
    command = kubectl + " apply -f - <<'EOF'\n" + CLUSTER_AUTOSCALER_EKS_RBAC.replace("<CLUSTER_NAME>", cluster_name) + "\nEOF"
    execute_command(command, dry_run)

def ensure_mp_role_name(cluster_name, dry_run):
    '''Set KeosCluster spec.control_plane.aws.mp_role_name to the clusterawsadm EKS nodegroup role when unset; cluster-operator uses it as roleName of every AWSManagedMachinePool'''

    print("[INFO] Ensuring KeosCluster spec.control_plane.aws.mp_role_name:", end=" ", flush=True)
    current, _ = run_command(f"{kubectl} -n cluster-{cluster_name} get keoscluster {cluster_name} -o jsonpath='{{.spec.control_plane.aws.mp_role_name}}'", allow_errors=True)
    if current.strip():
        print(f"SKIP (already set: {current.strip()})")
        return
    manual_patch = (f"kubectl -n cluster-{cluster_name} patch keoscluster {cluster_name} --type=merge -p "
                    f"'{{\"spec\":{{\"control_plane\":{{\"aws\":{{\"mp_role_name\":\"{EKS_NODEGROUP_ROLE}\"}}}}}}}}'")
    role, err = run_command(f"aws iam get-role --role-name {EKS_NODEGROUP_ROLE} --query Role.RoleName --output text", allow_errors=True)
    if role.strip() != EKS_NODEGROUP_ROLE:
        print("WARN")
        print(f"[WARN] IAM role {EKS_NODEGROUP_ROLE} not found or not readable: {err.strip()}")
        print(f"[WARN] To give MachinePools a fixed role, create it (clusterawsadm bootstrap iam create-cloudformation-stack) and run: {manual_patch}")
        return
    if dry_run:
        print("DRY-RUN")
        return
    print("role found")
    # The KeosCluster webhook rejects updates until the cluster is ready (e.g. right after a k8s_version bump)
    try:
        wait_for_keoscluster_settled(cluster_name)
    except Exception as e:
        print("TIMEOUT")
        print(f"[WARN] {e}: mp_role_name not set. Once the KeosCluster is ready, run: {manual_patch}")
        return
    print("[INFO] Setting KeosCluster spec.control_plane.aws.mp_role_name:", end=" ", flush=True)
    patch = json.dumps({"spec": {"control_plane": {"aws": {"mp_role_name": EKS_NODEGROUP_ROLE}}}})
    out, err = run_command(f"{kubectl} -n cluster-{cluster_name} patch keoscluster {cluster_name} --type=merge -p '{patch}'", allow_errors=True)
    if "patched" not in out:
        print("WARN")
        print(f"[WARN] Could not set mp_role_name: {err.strip()}")
        print(f"[WARN] Run it by hand: {manual_patch}")
        return
    print("OK")

def run_aws_iam(command):
    '''Run an AWS CLI IAM command, retrying up to 3 times, 5 s apart, a failure other than AccessDenied, NoSuchEntity or EntityAlreadyExists'''

    for attempt in range(3):
        out, err = run_command(command, allow_errors=True)
        if not err.strip() or any(code in err for code in ("AccessDenied", "NoSuchEntity", "EntityAlreadyExists")) or attempt == 2:
            return out, err
        time.sleep(5)

def ensure_cluster_autoscaler_aws_iam(dry_run):
    '''Create the cluster-autoscaler aws policy when missing, as create cluster, and attach it to the MachinePool and MachineDeployment node roles: the CA aws pods run on either'''

    print(f"[INFO] Ensuring IAM policy {CLUSTER_AUTOSCALER_AWS_POLICY_NAME} on the node roles:", end=" ", flush=True)
    account, err = run_command("aws sts get-caller-identity --query Account --output text", allow_errors=True)
    if not account.strip():
        print("FAILED")
        print(f"[ERROR] Could not get the AWS account id: {err.strip()}")
        sys.exit(1)
    policy_arn = f"arn:aws:iam::{account.strip()}:policy/{CLUSTER_AUTOSCALER_AWS_POLICY_NAME}"
    manual = (f"aws iam create-policy --policy-name {CLUSTER_AUTOSCALER_AWS_POLICY_NAME} --policy-document '{CLUSTER_AUTOSCALER_AWS_POLICY_DOCUMENT}' (if missing); "
              f"aws iam attach-role-policy --role-name <{EKS_NODEGROUP_ROLE}|{EKS_NODES_ROLE}> --policy-arn {policy_arn}")
    get_policy = f"aws iam get-policy --policy-arn {policy_arn} --query Policy.Arn --output text"
    out, err = run_aws_iam(get_policy)
    actions = []
    if out.strip() != policy_arn:
        if "NoSuchEntity" not in err:
            print("FAILED")
            print(f"[ERROR] Could not read the IAM policy {policy_arn}: {err.strip()}")
            print(f"[ERROR] Grant the permission or run it by hand, then relaunch: {manual}")
            sys.exit(1)
        actions.append(("create-policy", f"aws iam create-policy --policy-name {CLUSTER_AUTOSCALER_AWS_POLICY_NAME} --policy-document '{CLUSTER_AUTOSCALER_AWS_POLICY_DOCUMENT}'"))
    for role in (EKS_NODEGROUP_ROLE, EKS_NODES_ROLE):
        out, err = run_aws_iam(f"aws iam list-attached-role-policies --role-name {role} --query 'AttachedPolicies[].PolicyArn' --output text")
        if err.strip():
            if "NoSuchEntity" in err:
                # MachinePools require this role (cluster-operator mp_role_name), so none can exist without it
                print(f"\n[WARN] IAM role {role} not found: create it (clusterawsadm bootstrap iam create-cloudformation-stack) and run: {manual}", end=" ", flush=True)
                continue
            print("FAILED")
            print(f"[ERROR] Could not list the policies of the IAM role {role}: {err.strip()}")
            print(f"[ERROR] Grant the permission or run it by hand, then relaunch: {manual}")
            sys.exit(1)
        if policy_arn not in out.split():
            actions.append((f"attach to {role}", f"aws iam attach-role-policy --role-name {role} --policy-arn {policy_arn}"))
    if not actions:
        print("SKIP (already attached)")
        return
    if dry_run:
        print("DRY-RUN (" + ", ".join(name for name, _ in actions) + ")")
        return
    for name, command in actions:
        _, err = run_aws_iam(command)
        if name == "create-policy" and "EntityAlreadyExists" in err:
            # Created in the meantime by another run in the same account
            out, err = run_aws_iam(get_policy)
            if out.strip() == policy_arn:
                continue
            err = err.strip() or f"EntityAlreadyExists, but get-policy returned '{out.strip()}'"
        if err.strip():
            print("FAILED")
            print(f"[ERROR] IAM {name} failed: {err.strip()}")
            print(f"[ERROR] Grant the permission or run it by hand, then relaunch: {manual}")
            sys.exit(1)
    print("OK (" + ", ".join(name for name, _ in actions) + ")")

def ensure_imds_allow(allow_gnp, deny_gnp, term, what, dry_run):
    '''Add term to the IMDS allow GlobalNetworkPolicy, as create cluster; True if the policy was patched'''

    print(f"[INFO] Allowing IMDS egress to the {what} pods (GlobalNetworkPolicy {allow_gnp}):", end=" ", flush=True)
    gnp = "globalnetworkpolicies.crd.projectcalico.org"
    selector, err = run_command(f"{kubectl} get {gnp} {allow_gnp} -o jsonpath='{{.spec.selector}}'", allow_errors=True)
    if "NotFound" in err:
        _, deny_err = run_command(f"{kubectl} get {gnp} {deny_gnp} -o name", allow_errors=True)
        if "NotFound" in deny_err:
            print(f"SKIP (no {deny_gnp}: IMDS egress is not restricted)")
            return False
        print("FAILED")
        print(f"[ERROR] {deny_gnp} exists but {allow_gnp} does not: the {what} could not reach IMDS")
        sys.exit(1)
    if err.strip() or not selector.strip():
        print("FAILED")
        print(f"[ERROR] Could not read {allow_gnp}: {err.strip()}")
        sys.exit(1)
    # A hand-applied patch may store the term with double quotes.
    if term in selector.replace('"', "'"):
        print("SKIP (already allowed)")
        return False
    patch_file = f"/tmp/imds-allow-{what.replace(' ', '-')}-patch.json"
    with open(patch_file, "w") as f:
        json.dump({"spec": {"selector": f"{selector.strip()} || {term}"}}, f)
    if dry_run:
        print("DRY-RUN")
        return False
    run_command(f"{kubectl} patch {gnp} {allow_gnp} --type=merge --patch-file {patch_file}")
    print("OK")
    return True

def ensure_imds_allow_cluster_autoscaler_aws(dry_run):
    '''Add the cluster-autoscaler aws pods to the IMDS allow GlobalNetworkPolicy, as create cluster'''

    ensure_imds_allow(IMDS_ALLOW_GNP, IMDS_DENY_GNP, IMDS_ALLOW_CLUSTER_AUTOSCALER_AWS_SELECTOR, "cluster-autoscaler aws", dry_run)

def write_cluster_autoscaler_aws_values(values_file):
    '''Values of the cluster-autoscaler aws release: MachinePool ASGs found by the create cluster CA tags, own lease next to the clusterapi CA'''

    name = keos_cluster["metadata"]["name"]
    values = {
        "cloudProvider": "aws",
        "awsRegion": keos_cluster["spec"]["region"],
        "autoDiscovery": {
            "clusterName": name,
            "tags": ["k8s.io/cluster-autoscaler/enabled", f"k8s.io/cluster-autoscaler/{name}"],
        },
        "fullnameOverride": CLUSTER_AUTOSCALER_AWS_DEPLOYMENT,
        # Installed but not running: the two instances cannot coexist (known issue), MachinePools are not used on upgraded clusters yet
        "replicaCount": 0,
        # The chart grants get/update only on the lease "cluster-autoscaler" and the ConfigMap "cluster-autoscaler-status", both used by the clusterapi CA
        "extraArgs": {
            "leader-elect-resource-name": CLUSTER_AUTOSCALER_AWS_RELEASE,
            "status-config-map-name": CLUSTER_AUTOSCALER_AWS_STATUS_CONFIGMAP,
        },
        "rbac": {"additionalRules": [{
            "apiGroups": ["coordination.k8s.io"],
            "resources": ["leases"],
            "resourceNames": [CLUSTER_AUTOSCALER_AWS_RELEASE],
            "verbs": ["get", "update"],
        }, {
            "apiGroups": [""],
            "resources": ["configmaps"],
            "resourceNames": [CLUSTER_AUTOSCALER_AWS_STATUS_CONFIGMAP],
            "verbs": ["delete", "get", "update"],
        }]},
    }
    with open(values_file, 'w') as file:
        yaml.safe_dump(values, file, default_flow_style=False)
    update_cluster_autoscaler_image_tag_value(values_file)

def ensure_aws_node_annotate_pod_ip_rbac(dry_run):
    '''Ensure the aws-node-annotate-pod-ip RBAC that create cluster applies (the vpc-cni addon re-apply drops patch on pods from aws-node)'''

    print("[INFO] Ensuring aws-node-annotate-pod-ip ClusterRole and ClusterRoleBinding:", end=" ", flush=True)
    command = kubectl + " apply -f - <<'EOF'\n" + AWS_NODE_ANNOTATE_POD_IP_RBAC + "\nEOF"
    execute_command(command, dry_run)

def scale_cluster_autoscaler(replicas, dry_run, deployment="cluster-autoscaler-clusterapi-cluster-autoscaler"):
    '''Scale cluster-autoscaler deployment and return the replicas it had (None if not deployed)'''

    command = kubectl + f" get deploy {deployment} -n kube-system --ignore-not-found -o=jsonpath='{{.spec.replicas}}'"
    output = execute_command(command, False, False)

    if output.strip() == "":
        print(f"[INFO] Cluster autoscaler {deployment} not deployed: SKIP")
        return None

    current_replicas = int(output)

    if current_replicas == replicas:
        print(f"[INFO] Cluster autoscaler {deployment} already at desired replicas: SKIP")
        return current_replicas

    scaling_type = "Scaling down" if current_replicas > replicas else "Scaling up"
    print(f"[INFO] {scaling_type} cluster autoscaler {deployment} replicas:", end=" ", flush=True)

    if dry_run:
        print("DRY-RUN")
        return current_replicas

    # Scale
    command = kubectl + f" scale deploy {deployment} -n kube-system --replicas={replicas}"
    execute_command(command, False, False)

    # Wait until ready
    command = kubectl + f" wait deployment {deployment} -n kube-system --for=condition=Available --timeout=5m"
    execute_command(command, False, False)

    print("OK")
    return current_replicas

def wait_for_keos_cluster(cluster_name, timeout_minutes):
    '''Wait for the KeosCluster to be ready'''

    command = (
        "kubectl wait --for=jsonpath=\"{.status.ready}\"=true KeosCluster "
        + cluster_name + " -n cluster-" + cluster_name + " --timeout "+timeout_minutes+"m"
    )
    execute_command(command, False, False)

def validate_helm_repository(helm_repository):
    '''Validate the Helm repository'''

    try:
        url = urlparse(helm_repository)
        if not all([url.scheme, url.netloc]):
            raise ValueError(f"The Helm repository '{helm_repository}' is invalid.")
    except ValueError:
        raise ValueError(f"The Helm repository '{helm_repository}' is invalid.")

CLOUD_REGISTRY_MARKERS = (".dkr.ecr.", ".azurecr.io", "-docker.pkg.dev")


def helm_credentials_for_other_cloud_host(credentials_url, repo_url, keos_repo_type=""):
    '''True when repo_url is on ECR/ACR/GAR and the secrets-file Helm credentials belong to another host: create sets
    those up without auth_required (the HelmRepository provider authenticates), so the old credentials must not be sent.
    Without a credentials url, a KeosCluster repository type other than ecr/acr/gar (e.g. generic) means the same.'''
    if not any(m in repo_url for m in CLOUD_REGISTRY_MARKERS):
        return False
    if credentials_url:
        return urlparse(credentials_url).netloc != urlparse(repo_url).netloc
    return keos_repo_type not in ("ecr", "acr", "gar")


def update_helm_repository(cluster_name, helm_repository, dry_run):
    '''Update the Helm repository'''

    wait_for_keos_cluster(cluster_name, "10")


    patch_helm_repository = [
        {"op": "replace", "path": "/spec/helm_repository/url", "value": helm_repository},
    ]

    patch_json = json.dumps(patch_helm_repository)
    command = f"{kubectl} -n cluster-{cluster_name} patch KeosCluster {cluster_name} --type='json' -p='{patch_json}'"
    execute_command(command, dry_run, False)

    existing_helmrepo, err = run_command(f"{kubectl} get helmrepository -n kube-system keos --ignore-not-found", allow_errors=True)
    if "doesn't have a resource type \"helmrepository\"" in err:
        existing_helmrepo = False

    if existing_helmrepo:
        # Same type create sets (oci:// -> oci, else default). Moving to another host on ECR/ACR/GAR drops the old
        # secretRef: those authenticate through the HelmRepository provider, as create sets them up without auth_required.
        patch_helmRepository = [
            {"op": "replace", "path": "/spec/url", "value": helm_repository},
            {"op": "add", "path": "/spec/type", "value": "oci" if helm_repository.startswith("oci://") else "default"},
        ]
        current_out, _ = run_command(f"{kubectl} get helmrepository -n kube-system keos -o jsonpath='{{.spec}}'", allow_errors=True)
        current_spec = json.loads(current_out or "{}")
        host_changed = urlparse(current_spec.get("url", "")).netloc != urlparse(helm_repository).netloc
        cloud_registry = any(m in helm_repository for m in CLOUD_REGISTRY_MARKERS)
        if "secretRef" in current_spec and host_changed and cloud_registry:
            patch_helmRepository.append({"op": "remove", "path": "/spec/secretRef"})
        patch_json = json.dumps(patch_helmRepository)
        command = f"{kubectl} -n kube-system patch helmrepository keos --type='json' -p='{patch_json}'"
        execute_command(command, dry_run, False)

    wait_for_keos_cluster(cluster_name, "10")

def execute_command(command, dry_run, result = True, max_retries=3, retry_delay=5):
    '''Execute a command and handle the output'''

    output = ""
    retries = 0

    while retries < max_retries:
        if dry_run:
            if result:
                print("DRY-RUN")
            return ""  # No output in dry-run mode
        else:
            status, output = subprocess.getstatusoutput(command)
            if status == 0:
                if result:
                    print("OK")
                return output
            else:
                retries += 1
                if retries < max_retries:
                    time.sleep(retry_delay)
                else:
                    print("FAILED")
                    print("[ERROR] " + output)
                    sys.exit(1)

def get_chart_version(chart, namespace):
    '''Get the version of a Helm chart'''

    command = helm + " -n " + namespace + " list"
    output = execute_command(command, False, False)
    for line in output.split("\n"):
        splitted_line = line.split()
        if chart == splitted_line[0]:
            # helm list output columns (0-indexed):
            # 0:NAME  1:NAMESPACE  2:REVISION  3:UPDATED(date)  4:UPDATED(time)
            # 5:UPDATED(timezone)  6:UPDATED(utc)  7:STATUS  8:CHART  9:APP_VERSION
            if chart == "cluster-operator":
                return splitted_line[9]
            else:
                return splitted_line[8].split("-")[-1]
    return None

def get_version(version):
    '''Get the version number'''

    return re.sub(r'\D', '', version)

def print_upgrade_support():
    '''Print the upgrade support message'''

    print("[WARN] Upgrading cloud-provisioner from a version minor than " + CLOUD_PROVISIONER_LAST_PREVIOUS_RELEASE + " to " + CLOUD_PROVISIONER + " is NOT SUPPORTED")
    print("[WARN] You have to upgrade to cloud-provisioner:"+ CLOUD_PROVISIONER_LAST_PREVIOUS_RELEASE + " first")
    sys.exit(0)

def request_confirmation():
    '''Request confirmation to continue'''

    enter = input("Press ENTER to continue upgrading the cluster or any other key to abort: ")
    if enter != "":
        sys.exit(0)

def get_keos_cluster_cluster_config():
    '''Get the KeosCluster and ClusterConfig objects'''

    try:
        keoscluster_list_output, err = run_command(kubectl + " get keoscluster -A -o json")
        keos_cluster = json.loads(keoscluster_list_output)["items"][0]
        clusterconfig_list_output, err = run_command(kubectl + " get clusterconfig -A -o json")
        cluster_config = json.loads(clusterconfig_list_output)["items"][0]
        return keos_cluster, cluster_config
    except Exception as e:
        print(f"[ERROR] {e}.")
        raise e


def preflight_cluster_health_checks(keos_cluster, cluster_name, provider):
    '''Verify the cluster is healthy before any mutating step — best-effort, skips checks it can't query.'''
    print("[INFO] Running pre-flight cluster health checks:")
    problems = []

    # 1. KeosCluster.status.ready
    ready = keos_cluster.get("status", {}).get("ready")
    if ready is not True:
        problems.append(f"KeosCluster.status.ready = {ready} (expected true) — the cluster is not in a stable reconciled state")

    # 2. Unhealthy pods cluster-wide
    pods_json, _ = run_command(f"{kubectl} get pods -A -o json", allow_errors=True)
    if pods_json:
        try:
            pods = json.loads(pods_json).get("items", [])
        except Exception:
            pods = []
        for pod in pods:
            name = f"{pod['metadata']['namespace']}/{pod['metadata']['name']}"
            phase = pod.get("status", {}).get("phase")
            if phase not in ("Running", "Succeeded", "Pending"):
                problems.append(f"Pod {name}: phase={phase}")
                continue
            bad_reasons = [
                cs["state"]["waiting"]["reason"]
                for cs in pod.get("status", {}).get("containerStatuses", [])
                if "waiting" in cs.get("state", {}) and cs["state"]["waiting"].get("reason") in
                   ("CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError")
            ]
            if bad_reasons:
                problems.append(f"Pod {name}: {', '.join(bad_reasons)}")

    # 3. CAPI / CAPX controller-manager HA replicas (Skind provider.go:1207/1275 expect 2)
    deployments = [("capi-system", "capi-controller-manager")]
    if provider == "aws":
        deployments.append(("capa-system", "capa-controller-manager"))
    elif provider == "gcp":
        deployments.append(("capg-system", "capg-controller-manager"))
    elif provider == "azure":
        deployments.append(("capz-system", "capz-controller-manager"))
        deployments.append(("capi-kubeadm-bootstrap-system", "capi-kubeadm-bootstrap-controller-manager"))
        deployments.append(("capi-kubeadm-control-plane-system", "capi-kubeadm-control-plane-controller-manager"))
    for namespace, deploy in deployments:
        available, err = run_command(
            f"{kubectl} -n {namespace} get deploy {deploy} -o jsonpath='{{.status.availableReplicas}}'",
            allow_errors=True
        )
        if "NotFound" in (err or ""):
            continue
        if available.strip() != "2":
            problems.append(f"Deployment {namespace}/{deploy}: availableReplicas={available.strip() or '0'} (expected 2 for HA) — a node hosting the only replica can deadlock draining during this upgrade")

    # 4. Machine objects stuck outside the normal lifecycle phases
    machines_json, _ = run_command(f"{kubectl} get machine -n cluster-{cluster_name} -o json", allow_errors=True)
    if machines_json:
        try:
            machines = json.loads(machines_json).get("items", [])
        except Exception:
            machines = []
        for m in machines:
            phase = m.get("status", {}).get("phase")
            if phase not in ("Running", "Provisioning", "Pending", "ScalingUp"):
                problems.append(f"Machine {m['metadata']['name']}: phase={phase} — resolve before upgrading, the upgrade will add more churn on top of this")

    # 5. Paused MachineDeployments (informational only — pausing is sometimes intentional)
    mds_json, _ = run_command(f"{kubectl} get machinedeployment -n cluster-{cluster_name} -o json", allow_errors=True)
    if mds_json:
        try:
            mds = json.loads(mds_json).get("items", [])
        except Exception:
            mds = []
        paused = [md["metadata"]["name"] for md in mds if md.get("spec", {}).get("paused")]
        if paused:
            print(f"    [INFO] Paused MachineDeployments (template changes won't roll out until unpaused): {', '.join(paused)}")

    # 6. Stale ENIConfig security group (PLT-4509 legacy, fixed in Skind commit 5010a9de).
    #    MachineDeployment nodes self-heal via CAPA's ensureSecurityGroups; MachinePool has no
    #    equivalent, so a new one would inherit the stale SG. Fixes the object here (non-blocking).
    if provider == "aws" and get_pods_cidr(keos_cluster):
        real_sg, _ = run_command(
            f"aws eks describe-cluster --name {cluster_name} "
            "--query cluster.resourcesVpcConfig.clusterSecurityGroupId --output text",
            allow_errors=True
        )
        real_sg = (real_sg or "").strip()
        if real_sg:
            eniconfig_json, _ = run_command(f"{kubectl} get eniconfig -o json", allow_errors=True)
            if eniconfig_json:
                try:
                    eniconfigs = json.loads(eniconfig_json).get("items", [])
                except Exception:
                    eniconfigs = []
                for ec in eniconfigs:
                    ec_name = ec["metadata"]["name"]
                    current_sgs = ec.get("spec", {}).get("securityGroups", [])
                    if current_sgs and current_sgs[0] != real_sg:
                        print(f"    [WARN] ENIConfig {ec_name} has a stale security group ({current_sgs[0]}, expected {real_sg}) — fixing")
                        run_command(
                            f'{kubectl} patch eniconfig {ec_name} --type=merge '
                            f'-p \'{{"spec":{{"securityGroups":["{real_sg}"]}}}}\'',
                            allow_errors=True
                        )

    # 7. Missing kubeadm RBAC binding for the apiserver's kubelet client (Azure VMs only, kubeadm-based
    #    CP). Self-corrects, not blocking.
    if provider == "azure":
        binding_out, _ = run_command(
            f"{kubectl} get clusterrolebinding kubeadm:apiserver-kubelet-client -o name", allow_errors=True
        )
        if not binding_out.strip():
            role_out, _ = run_command(
                f"{kubectl} get clusterrole system:kubelet-api-admin -o name", allow_errors=True
            )
            if role_out.strip():
                import tempfile
                print("    [WARN] ClusterRoleBinding kubeadm:apiserver-kubelet-client is missing "
                      "(kubeadm bootstrap step) — without it CAPI's etcd health checks can hang "
                      "a k8s_version bump indefinitely. Creating it now.")
                with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
                    f.write(
                        "apiVersion: rbac.authorization.k8s.io/v1\n"
                        "kind: ClusterRoleBinding\n"
                        "metadata:\n"
                        "  name: kubeadm:apiserver-kubelet-client\n"
                        "roleRef:\n"
                        "  apiGroup: rbac.authorization.k8s.io\n"
                        "  kind: ClusterRole\n"
                        "  name: system:kubelet-api-admin\n"
                        "subjects:\n"
                        "  - kind: User\n"
                        "    name: kube-apiserver-kubelet-client\n"
                        "    apiGroup: rbac.authorization.k8s.io\n"
                    )
                    manifest_path = f.name
                run_command(f"{kubectl} apply -f {manifest_path}", allow_errors=True)
                os.unlink(manifest_path)
            else:
                print("    [WARN] ClusterRoleBinding kubeadm:apiserver-kubelet-client is missing, but "
                      "the built-in role system:kubelet-api-admin is also missing — skipping auto-fix "
                      "(unexpected apiserver bootstrap state, needs manual investigation)")

    if not problems:
        print("    OK: no issues found")
        return

    print(f"    [WARN] {len(problems)} issue(s) found:")
    for p in problems:
        print(f"      - {p}")

    if config["skip_preflight_checks"]:
        print("    [WARN] --skip-preflight-checks set: continuing anyway")
        return
    if config["dry_run"]:
        print("    [INFO] dry-run: would abort here without --skip-preflight-checks")
        return

    raise Exception(f"{len(problems)} pre-flight issue(s) found — fix them first, or re-run with --skip-preflight-checks if you accept the risk")

SENSITIVE_ENV_VARS = [
    "AWS_B64ENCODED_CREDENTIALS",
    "GCP_B64ENCODED_CREDENTIALS",
    "GITHUB_TOKEN",
    "AZURE_CLIENT_SECRET_B64",
]

SENSITIVE_CLI_FLAGS = ["--password", "--client-secret", "-p"]

def redact_command(command):
    '''Redact known sensitive env var assignments and CLI secret flags before logging/raising a command string'''
    safe_command = command
    for var in SENSITIVE_ENV_VARS:
        safe_command = re.sub(rf"{var}=\S+", f"{var}=<redacted>", safe_command)
    for flag in SENSITIVE_CLI_FLAGS:
        safe_command = re.sub(rf"(?<!\S){re.escape(flag)}\s+\S+", f"{flag} <redacted>", safe_command)
    return safe_command

def run_command(command, allow_errors=False, retries=3, retry_delay=2):

    if config["dry_run"]:
        mutating_keywords = [
            " apply ",
            " patch ",
            " delete ",
            " scale ",
            " create ",
            " annotate ",
            " label ",
            " upgrade apply ",
        ]

        normalized_command = f" {command.lower()} "

        if any(keyword in normalized_command for keyword in mutating_keywords):
            print("[DRY-RUN] Skipping mutating command")
            return "", ""

    attempts = 0

    while attempts <= retries:
        result = subprocess.run(command, shell=True, capture_output=True, text=True)

        if result.returncode == 0:
            return result.stdout, result.stderr

        # If the command fails and the error is allowed, return the result without raising an exception
        if allow_errors:
            return result.stdout, result.stderr

        # If the command fails and the error is not allowed, but there are retries left, wait and retry
        attempts += 1
        if attempts > retries:
            raise Exception(f"Error executing '{redact_command(command)}': {result.stderr}")

        time.sleep(retry_delay)

def get_helm_repository(keos_cluster):
    '''Get the Helm registry URL'''

    try:
        helm_repository = keos_cluster["spec"]["helm_repository"]["url"]

        if helm_repository:
            return helm_repository
        else:
            return None
    except KeyError as e:
        return None

def get_deploy_version(deploy, namespace, container):
    '''Get the version of a deployment'''

    command = f"{kubectl} -n " + namespace + " get deploy " + deploy + " -o json  | jq -r '.spec.template.spec.containers[].image' | grep '" + container + "' | cut -d: -f2"
    output = execute_command(command, False, False)
    return output.split("@")[0]

def update_annotation_label(annotation_label_key, annotation_label_value, resources, type="annotation"):
    '''Update the annotation or label of a resource'''

    for resource in resources:
        kind = resource["kind"]
        name = resource["name"]
        ns = resource.get("namespace")
        action_type = "annotate"
        if type == "label":
            action_type = "label"
        try:
            command = f"{kubectl} get {kind} {name} "
            if ns:
                command = command + f" -n {ns}"
            output, err = run_command(command, allow_errors=True)
            if "not found" in err.lower():

                continue
        except Exception as e:
            print("FAILED")
            print(f"[ERROR] Error checking the existence of {kind} {name}: {e}")
            return

        command = f"{kubectl} {action_type} {kind} {name} {annotation_label_key}={annotation_label_value} --overwrite "
        if ns:
            command = command + f" -n {ns}"
        output, err = run_command(command)

def get_keos_registry_url(keos_cluster):
    '''Get the Keos registry URL'''

    docker_registries = keos_cluster["spec"]["docker_registries"]
    for registry in docker_registries:
        if registry.get("keos_registry", False):
            return registry["url"]
    return ""

def is_ecr_pull_through_enabled(keos_cluster):
    '''Return True if ECR pull-through cache is enabled in the cluster or forced via --ecr-pull-through flag'''

    if config.get("ecr_pull_through", False):
        return True
    for registry in keos_cluster["spec"].get("docker_registries", []):
        if registry.get("ecr_pull_through_cache_enabled", False):
            return True
    return False

def get_pods_cidr(keos_cluster):
    '''Get the pods CIDR'''

    try:
        return keos_cluster["spec"]["networks"]["pods_cidr"]
    except KeyError:
        return ""

def cp_global_network_policy(action, keos_cluster, backup_dir, dry_run):
    '''Widen/restore the Calico allow-all-traffic-from-control-plane GNP around a CP
    version bump (Azure) — ported from Skind 0.17.0-0.7.5.'''

    check_cmd = f"{kubectl} get GlobalNetworkPolicy allow-all-traffic-from-control-plane"
    _, err = run_command(check_cmd, allow_errors=True)
    if err:
        return

    calico_backup_dir = backup_dir + "/calico"
    backup_file = calico_backup_dir + "/allow-all-traffic-from-control-plane_gnp.yaml"

    if action == "patch":
        print("[INFO] Applying temporary allow-control-plane GlobalNetworkPolicy:", end=" ", flush=True)
        if dry_run:
            print("DRY-RUN")
            return
        os.makedirs(calico_backup_dir, exist_ok=True)
        run_command(f"{kubectl} get GlobalNetworkPolicy allow-all-traffic-from-control-plane -o yaml > {backup_file}")

        networks = keos_cluster["spec"].get("networks", {})
        vpc_cidr = networks.get("vpc_cidr", "10.0.0.0/16")
        pods_cidr = networks.get("pods_cidr", "192.168.0.0/16")
        patch = {"spec": {"order": 0, "selector": "all()", "ingress": [
            {"action": "Allow", "source": {"nets": [vpc_cidr, pods_cidr]}}
        ]}}
        patch_file = "/tmp/allow_cp_temporal_gnp.yaml"
        with open(patch_file, 'w') as f:
            yaml.dump(patch, f, default_flow_style=False)
        run_command(f"{kubectl} patch GlobalNetworkPolicy allow-all-traffic-from-control-plane --type merge --patch-file {patch_file}")
        os.remove(patch_file)
        print("OK")

    elif action == "restore":
        print("[INFO] Restoring allow-control-plane GlobalNetworkPolicy:", end=" ", flush=True)
        if dry_run:
            print("DRY-RUN")
            return
        encapsulation = "vxlan"
        nodes_raw, _ = run_command(f"{kubectl} get node -lkubernetes.io/os=linux,node-role.kubernetes.io/control-plane= -o json")
        control_plane_nodes = json.loads(nodes_raw)
        rendered = Template('''
apiVersion: crd.projectcalico.org/v1
kind: GlobalNetworkPolicy
metadata:
  name: allow-all-traffic-from-control-plane
spec:
  order: 0
  selector: all()
  ingress:
  - action: Allow
    source:
      nets:
{% for item in control_plane_nodes['items'] %}
{% set node = item.metadata %}
{% if 'projectcalico.org/IPv4IPIPTunnelAddr' in node.annotations %}
      - {{ node.annotations['projectcalico.org/IPv4IPIPTunnelAddr'] }}/32
{% elif 'projectcalico.org/IPv4VXLANTunnelAddr' in node.annotations %}
      - {{ node.annotations['projectcalico.org/IPv4VXLANTunnelAddr'] }}/32
{% endif %}
{% for address in item.status.addresses %}
{% if address.type == 'InternalIP' %}
      - {{ address.address }}/32
{% endif %}
{% endfor %}
{% endfor %}
''').render(control_plane_nodes=control_plane_nodes, encapsulation=encapsulation)
        restore_file = "/tmp/allow_cp_gnp.yaml"
        with open(restore_file, 'w') as f:
            f.write(rendered)
        run_command(f"{kubectl} patch GlobalNetworkPolicy allow-all-traffic-from-control-plane --type merge --patch-file {restore_file}")
        os.remove(restore_file)
        print("OK")

def capsule_nodes_webhook(action, backup_dir, dry_run):
    '''Remove/restore capsule's nodes webhook entry — can block a new CP Machine's join (PLT-3295).'''

    webhook_config = "capsule-validating-webhook-configuration"
    raw, err = run_command(f"{kubectl} get validatingwebhookconfigurations {webhook_config} -o json", allow_errors=True)
    if err:
        return
    config_json = json.loads(raw)
    webhook_names = [w["name"] for w in config_json.get("webhooks", [])]
    if "nodes.capsule.clastix.io" not in webhook_names and action == "patch":
        return

    capsule_backup_dir = backup_dir + "/capsule"
    backup_file = capsule_backup_dir + "/nodes-webhook-entry.json"

    if action == "patch":
        print("[INFO] Removing nodes.capsule.clastix.io webhook for the CP bump:", end=" ", flush=True)
        if dry_run:
            print("DRY-RUN")
            return
        os.makedirs(capsule_backup_dir, exist_ok=True)
        nodes_webhook = next(w for w in config_json["webhooks"] if w["name"] == "nodes.capsule.clastix.io")
        with open(backup_file, 'w') as f:
            json.dump(nodes_webhook, f)
        config_json["webhooks"] = [w for w in config_json["webhooks"] if w["name"] != "nodes.capsule.clastix.io"]
        patch_file = "/tmp/capsule_validating_without_nodes.json"
        with open(patch_file, 'w') as f:
            json.dump(config_json, f)
        run_command(f"{kubectl} replace -f {patch_file}")
        os.remove(patch_file)
        print("OK")

    elif action == "restore":
        print("[INFO] Restoring nodes.capsule.clastix.io webhook:", end=" ", flush=True)
        if dry_run:
            print("DRY-RUN")
            return
        if not os.path.exists(backup_file):
            print("SKIPPED (no backup found — entry was already present)")
            return
        if "nodes.capsule.clastix.io" in webhook_names:
            print("SKIPPED (already present)")
            return
        with open(backup_file) as f:
            nodes_webhook = json.load(f)
        config_json["webhooks"].append(nodes_webhook)
        patch_file = "/tmp/capsule_validating_with_nodes.json"
        with open(patch_file, 'w') as f:
            json.dump(config_json, f)
        run_command(f"{kubectl} replace -f {patch_file}")
        os.remove(patch_file)
        print("OK")

def is_private_registry_enabled(cluster_config):
    '''Return the effective private registry setting'''

    return cluster_config.get("spec", {}).get("private_registry", False) or config.get("private", False)

def is_private_helm_repo_enabled(cluster_config):
    '''Return the effective private Helm repository setting'''
    return cluster_config.get("spec", {}).get("private_helm_repo", False) or config.get("private", False)

def render_values_template(values_file, keos_cluster, cluster_config):
    '''Render the values template'''

    try:
        values_params = {
            "private": is_private_registry_enabled(cluster_config),
            "cluster_name": keos_cluster["metadata"]["name"],
            "registry": get_keos_registry_url(keos_cluster),
            "provider": keos_cluster["spec"]["infra_provider"],
            "managed_cluster": keos_cluster["spec"]["control_plane"]["managed"]
        }

        template = env.get_template(values_file)
        rendered_values = template.render(values_params)
        return rendered_values
    except Exception as e:
        raise e

def rewrite_values_image_registry(values, registry_url, chart_name):
    '''Move the image references of a chart's values to the keos registry, as create cluster renders them in private mode'''

    registry_url = registry_url.rstrip("/")
    registry_path_segments = len([s for s in registry_url.split("/")[1:] if s])
    line_re = re.compile(r'^(\s*-?\s*(?:image|repository|registry|imageRepository|baseRepo):\s*["\']?)([^"\'\s#]+)(["\']?\s*)$')
    changes = []
    lines = values.split("\n")
    for i, line in enumerate(lines):
        match = line_re.match(line)
        if not match:
            continue
        ref = match.group(2)
        if ref == registry_url or ref.startswith(registry_url + "/"):
            continue
        host, _, rest = ref.partition("/")
        is_public = host in PUBLIC_IMAGE_REGISTRIES
        is_private = host in GCR_IMAGE_REGISTRIES or any(p in host for p in PRIVATE_IMAGE_REGISTRY_PATTERNS)
        if not (is_public or is_private) or any(host.startswith(p) for p in PROVIDER_OWNED_IMAGE_REGISTRIES):
            continue
        if is_private:
            # An old keos registry carries the same number of path segments (GAR project/repo, ACR prefix) as the current one.
            rest = "/".join(rest.split("/")[registry_path_segments:]) if rest else rest
        new_ref = registry_url + ("/" + rest if rest else "")
        lines[i] = match.group(1) + new_ref + match.group(3)
        changes.append(f"{ref} -> {new_ref}")
    if changes:
        print(f"\n[INFO] Moving the {chart_name} images to the keos registry: " + ", ".join(changes), end=" ", flush=True)
    return "\n".join(lines)

def create_default_values(chart_name, namespace, values_file, provider):
    '''Create defaults values file'''

    charts_requiring_values_update_all = []
    charts_requiring_values_update_provider = []
    try:
        if chart_name in charts_requiring_values_update_all:
            values = render_values_template( f"values/{chart_name}_default_values.tmpl", keos_cluster, cluster_config)
        elif chart_name in charts_requiring_values_update_provider:
            values = render_values_template( f"values/{provider}/{chart_name}_default_values.tmpl", keos_cluster, cluster_config)
        else:
            values, err = run_command(f"{helm} get values {chart_name} -n {namespace} --output yaml")
        if is_private_registry_enabled(cluster_config):
            values = rewrite_values_image_registry(values, get_keos_registry_url(keos_cluster), chart_name)
        if is_ecr_pull_through_enabled(keos_cluster):
            registry_url = get_keos_registry_url(keos_cluster)
            pull_through_substitutions = [
                (f"{registry_url}/tigera",    f"{registry_url}/quay/tigera"),
                (f"{registry_url}/jetstack",  f"{registry_url}/quay/jetstack"),
                (f"{registry_url}/fluxcd",    f"{registry_url}/ghcr/fluxcd"),
                (f"{registry_url}/autoscaling", f"{registry_url}/k8s/autoscaling"),
                (f"{registry_url}/eks/",      f"{registry_url}/ecrpublic/eks/"),
            ]
            for old, new in pull_through_substitutions:
                values = values.replace(old, new)
        run_command(f"echo '{values}' > {values_file}")
    except Exception as e:
        raise

def update_cluster_operator_image_tag_value(values_file, cluster_operator_version):
    '''Update cluster-operator image tag value'''

    try:
        with open(values_file, 'r') as file:
            values = yaml.safe_load(file)

        values['app']['containers']['controllerManager']['image']['tag'] = cluster_operator_version

        with open(values_file, 'w') as file:
            yaml.safe_dump(values, file, default_flow_style=False)

    except Exception as e:
        print(f"An error occurred: {e}")

def update_flux_image_tag_values(values_file):
    '''Set the flux2 controller image tags of the target chart, as create cluster does, dropping stale pinned tags of disabled controllers'''

    try:
        with open(values_file, 'r') as file:
            values = yaml.safe_load(file) or {}

        for component, tag in FLUX_IMAGE_TAGS.items():
            if not isinstance(values.get(component), dict):
                values[component] = {}
            values[component]['tag'] = tag
        for component in ("notificationController", "imageAutomationController", "imageReflectionController"):
            if isinstance(values.get(component), dict):
                values[component].pop('tag', None)

        with open(values_file, 'w') as file:
            yaml.safe_dump(values, file, default_flow_style=False)

    except Exception as e:
        print(f"An error occurred: {e}")

def update_cluster_autoscaler_image_tag_value(values_file):
    '''Set the cluster-autoscaler image as create cluster 1.35 does: the upstream image of the target minor, from the
    keos registry with a private registry (under the k8s/ prefix with ECR pull-through), from registry.k8s.io otherwise,
    whatever create_default_values() left.'''

    try:
        with open(values_file, 'r') as file:
            values = yaml.safe_load(file)

        image = values.setdefault('image', {})
        image['tag'] = CLUSTER_AUTOSCALER_VERSION
        registry_url = get_keos_registry_url(keos_cluster).rstrip("/")
        if is_private_registry_enabled(cluster_config) and registry_url:
            pull_through_prefix = "/k8s" if is_ecr_pull_through_enabled(keos_cluster) else ""
            image['repository'] = f"{registry_url}{pull_through_prefix}/{CLUSTER_AUTOSCALER_REPOSITORY}"
        else:
            image['repository'] = f"registry.k8s.io/{CLUSTER_AUTOSCALER_REPOSITORY}"
        print(f"\n[INFO] cluster-autoscaler image: {image.get('repository', '<chart default>')}:{image['tag']}", end=" ", flush=True)

        with open(values_file, 'w') as file:
            yaml.safe_dump(values, file, default_flow_style=False)

    except Exception as e:
        print(f"An error occurred: {e}")

def update_cloud_provider_azure_image_tag_value(values_file):
    '''Pin CCM/cloud-node-manager imageTag to a known-published version for the
    cluster's CURRENT k8s minor (chart upgrades run before bump_k8s_version()).'''

    try:
        current_minor = ".".join(keos_cluster["spec"]["k8s_version"].lstrip("v").split(".")[:2])
        ccm_tag = CLOUD_PROVIDER_AZURE_CCM_VERSION_BY_MINOR.get(current_minor)
        if not ccm_tag:
            print(f"[WARN] No known-good cloud-provider-azure CCM tag for k8s {current_minor} — leaving chart defaults as-is")
            return

        with open(values_file, 'r') as file:
            values = yaml.safe_load(file)

        for component in ("cloudControllerManager", "cloudNodeManager"):
            section = values.setdefault(component, {})
            repo = section.get("imageRepository", "")
            if repo and "/oss/v2/kubernetes" not in repo:
                repo = repo.replace("/oss/kubernetes", "/oss/v2/kubernetes")
            section["imageRepository"] = repo
            section["imageTag"] = ccm_tag

        with open(values_file, 'w') as file:
            yaml.safe_dump(values, file, default_flow_style=False)

    except Exception as e:
        print(f"An error occurred: {e}")

# Values ConfigMaps of the azurefile-csi-driver HelmRelease: the second one is the user's and wins
AZUREFILE_DEFAULT_VALUES_CONFIGMAP = "00-azurefile-csi-driver-helm-chart-default-values"
AZUREFILE_OVERRIDE_VALUES_CONFIGMAP = "02-azurefile-csi-driver-helm-chart-override-values"

def request_helmrelease_reconcile(release_name, namespace):
    '''Ask Flux to reconcile a HelmRelease now and return the token it reports in status.lastHandledReconcileAt'''

    token = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    run_command(f"{kubectl} annotate helmrelease {release_name} -n {namespace} reconcile.fluxcd.io/requestedAt={token} --overwrite")
    return token

def pin_cloud_provider_azure_ccm_to_current_minor(cluster_name, dry_run):
    '''Azure, at the end of the run: set the CCM/cloud-node-manager tag of the minor the cluster is at now.
    The chart phase pinned the minor the cluster had then, and skips the chart on a relaunch.'''

    namespace = "kube-system"
    configmap = "00-cloud-provider-azure-helm-chart-default-values"
    components = ("cloudControllerManager", "cloudNodeManager")
    k8s_version, _ = run_command(f"{kubectl} get keoscluster {cluster_name} -n cluster-{cluster_name} -o jsonpath='{{.spec.k8s_version}}'")
    minor = ".".join(k8s_version.strip().lstrip("v").split(".")[:2])
    ccm_tag = CLOUD_PROVIDER_AZURE_CCM_VERSION_BY_MINOR.get(minor)
    print(f"[INFO] Setting cloud-provider-azure CCM/cloud-node-manager to the tag of k8s {minor}:", end=" ", flush=True)
    if not ccm_tag:
        print(f"SKIP (no known-good tag for k8s {minor})")
        return
    values_yaml, _ = run_command(f"{kubectl} get configmap {configmap} -n {namespace} -o jsonpath='{{.data.values\\.yaml}}'", allow_errors=True)
    if not values_yaml:
        print(f"SKIP (ConfigMap {namespace}/{configmap} not found)")
        return
    values = yaml.safe_load(values_yaml) or {}
    current = {c: (values.get(c) or {}).get("imageTag") for c in components}
    if all(tag == ccm_tag for tag in current.values()):
        print(f"OK (already {ccm_tag})")
        return
    if dry_run:
        print(f"DRY-RUN ({current} -> {ccm_tag})")
        return

    for c in components:
        values.setdefault(c, {})["imageTag"] = ccm_tag
    values_file = "/tmp/cloud-provider-azure_ccm_values.yaml"
    with open(values_file, "w") as f:
        yaml.safe_dump(values, f, default_flow_style=False)
    create_configmap_from_values(configmap, namespace, values_file)
    os.remove(values_file)

    # The HelmRelease reads this ConfigMap through valuesFrom: request a reconcile and wait until Flux handled it
    token = request_helmrelease_reconcile("cloud-provider-azure", namespace)
    deadline = time.time() + 600
    while True:
        handled, _ = run_command(f"{kubectl} get helmrelease cloud-provider-azure -n {namespace} -o jsonpath='{{.status.lastHandledReconcileAt}}'", allow_errors=True)
        if handled and handled.strip() == token:
            break
        if time.time() > deadline:
            raise Exception(f"HelmRelease {namespace}/cloud-provider-azure did not handle the reconcile requested at {token} in 10m")
        time.sleep(10)
    wait_for_helmrelease_ready("cloud-provider-azure", namespace)
    run_command(f"{kubectl} -n {namespace} rollout status deploy cloud-controller-manager --timeout 10m")
    run_command(f"{kubectl} -n {namespace} rollout status ds cloud-node-manager --timeout 10m")
    print(f"OK ({current} -> {ccm_tag})")

def set_chart_image_pins(values, pins):
    '''Set the repository and tag of every image in pins (path of keys in the chart values -> (repository, tag)), keeping the rest of the values, baseRepo included'''

    for path, (repository, tag) in pins.items():
        section = values
        for key in path:
            if not isinstance(section.get(key), dict):
                section[key] = {}
            section = section[key]
        section["repository"] = repository
        section["tag"] = tag

def update_azuredisk_csi_driver_image_tag_value(values_file):
    '''Set the azuredisk-csi-driver sidecar repositories and tags as create cluster does, keeping baseRepo'''

    try:
        with open(values_file, 'r') as file:
            values = yaml.safe_load(file) or {}

        set_chart_image_pins(values, AZUREDISK_CSI_DRIVER_IMAGES)

        with open(values_file, 'w') as file:
            yaml.safe_dump(values, file, default_flow_style=False)

    except Exception as e:
        print(f"An error occurred: {e}")

def update_azurefile_csi_driver_image_tag_value(values_file):
    '''Set the azurefile-csi-driver image repositories and tags and the controller tolerations as create cluster does, keeping baseRepo'''

    try:
        with open(values_file, 'r') as file:
            values = yaml.safe_load(file) or {}

        set_chart_image_pins(values, AZUREFILE_CSI_DRIVER_IMAGES)

        # Keeps the controller off the control plane: its cloud config carries the nodes identity, which control-plane VMs lack
        if not isinstance(values.get("controller"), dict):
            values["controller"] = {}
        values["controller"]["tolerations"] = {}

        # The driver runs apt-get update on every node to install aznfs, which fails on nodes whose image has an expired
        # Kubernetes apt key: off while the nodes are the old ones, enable_azurefile_aznfs() turns it on at the end
        if azurefile_aznfs_override() is None and azurefile_aznfs_pending():
            if not isinstance(values.get("node"), dict):
                values["node"] = {}
            if not isinstance(values["node"].get("azurefileProxy"), dict):
                values["node"]["azurefileProxy"] = {}
            values["node"]["azurefileProxy"]["installAznfsMount"] = False

        with open(values_file, 'w') as file:
            yaml.safe_dump(values, file, default_flow_style=False)

    except Exception as e:
        print(f"An error occurred: {e}")

def azurefile_aznfs_pending():
    '''Whether aznfs has to be off in the chart phase and enabled at the end: the cluster is below the target minor, or an
    earlier run left the value in the default ConfigMap (false: still disabled, true: enabled but not confirmed)'''

    return (parse_k8s_minor(keos_cluster["spec"]["k8s_version"]) < parse_k8s_minor(config["k8s_version"])
            or azurefile_aznfs_value(AZUREFILE_DEFAULT_VALUES_CONFIGMAP) is not None)

def azurefile_aznfs_value(configmap):
    '''node.azurefileProxy.installAznfsMount in a values ConfigMap of azurefile-csi-driver, None if it is not set'''

    values_yaml, _ = run_command(f"{kubectl} get configmap {configmap} -n kube-system --ignore-not-found -o jsonpath='{{.data.values\\.yaml}}'")
    values = yaml.safe_load(values_yaml or "") or {}
    return ((values.get("node") or {}).get("azurefileProxy") or {}).get("installAznfsMount")

def azurefile_aznfs_override():
    '''The value the user set in the override ConfigMap: it wins over the default values, so the script leaves it alone'''

    return azurefile_aznfs_value(AZUREFILE_OVERRIDE_VALUES_CONFIGMAP)

def get_azurefile_node_daemonset():
    '''csi-azurefile-node as (INSTALL_AZNFS_MOUNT of its pod template, updated and ready pods, desired pods, whether the rollout is complete)'''

    output, _ = run_command(f"{kubectl} get daemonset csi-azurefile-node -n kube-system -o json", allow_errors=True)
    try:
        ds = json.loads(output)
    except (ValueError, TypeError):
        return None, 0, 0, False
    aznfs = next((env.get("value") for c in ds["spec"]["template"]["spec"].get("initContainers") or []
                  for env in c.get("env") or [] if env.get("name") == "INSTALL_AZNFS_MOUNT"), None)
    status = ds.get("status", {})
    desired = status.get("desiredNumberScheduled", 0)
    updated = status.get("updatedNumberScheduled", 0)
    complete = (status.get("observedGeneration") == ds["metadata"].get("generation")
                and updated == desired and status.get("numberAvailable", 0) == desired)
    return aznfs, updated, desired, complete

def warn_azurefile_encrypted_nfs_volumes():
    '''Name the NFS volumes with encryption in transit: they need aznfs, which the new nodes do not have until the end'''

    output, _ = run_command(f"{kubectl} get persistentvolumes -o json")
    volumes = []
    for pv in json.loads(output).get("items", []):
        csi = pv["spec"].get("csi") or {}
        # The driver reads the parameter names case-insensitively
        attributes = {k.lower(): str(v).lower() for k, v in (csi.get("volumeAttributes") or {}).items()}
        if csi.get("driver") == "file.csi.azure.com" and attributes.get("encryptintransit") == "true":
            volumes.append(pv["metadata"]["name"])
    if volumes:
        print(f"[WARN] NFS volumes with encryption in transit cannot be mounted on the new nodes until aznfs is enabled at the end of the upgrade: {', '.join(volumes)}")

def report_azurefile_aznfs():
    '''After the chart upgrade: say whether the running driver installs aznfs on the nodes'''

    if not azurefile_aznfs_pending():
        return
    override = azurefile_aznfs_override()
    if override is not None:
        print(f"[INFO] azurefile-csi-driver: aznfs installation set to {str(override).lower()} in {AZUREFILE_OVERRIDE_VALUES_CONFIGMAP}: left as is")
        return
    warn_azurefile_encrypted_nfs_volumes()
    print("[INFO] Disabling the aznfs installation of azurefile-csi-driver until the nodes are replaced:", end=" ", flush=True)
    if config["dry_run"]:
        print("DRY-RUN")
        return
    for attempt in range(3):
        aznfs, _, _, _ = get_azurefile_node_daemonset()
        if aznfs is not None:
            break
        time.sleep(5)
    if aznfs == "true":
        raise Exception("DaemonSet kube-system/csi-azurefile-node still has INSTALL_AZNFS_MOUNT=true")
    if aznfs is None:
        # The chart is Ready: not being able to read the value is no reason to stop the upgrade
        print("NOT VERIFIED")
        print("[WARN] Could not read INSTALL_AZNFS_MOUNT in DaemonSet kube-system/csi-azurefile-node")
        return
    print("OK (verified in the DaemonSet: INSTALL_AZNFS_MOUNT=false)")

def set_azurefile_aznfs_default_value(enabled):
    '''Write installAznfsMount in the default values ConfigMap (None: remove the key, back to the chart default, which is on)
    and ask Flux to apply it'''

    values_yaml, _ = run_command(f"{kubectl} get configmap {AZUREFILE_DEFAULT_VALUES_CONFIGMAP} -n kube-system -o jsonpath='{{.data.values\\.yaml}}'")
    values = yaml.safe_load(values_yaml) or {}
    if enabled is None:
        values["node"]["azurefileProxy"].pop("installAznfsMount", None)
        if not values["node"]["azurefileProxy"]:
            del values["node"]["azurefileProxy"]
        if not values["node"]:
            del values["node"]
    else:
        values.setdefault("node", {}).setdefault("azurefileProxy", {})["installAznfsMount"] = enabled
    values_file = "/tmp/azurefile-csi-driver_aznfs_values.yaml"
    with open(values_file, "w") as f:
        yaml.safe_dump(values, f, default_flow_style=False)
    create_configmap_from_values(AZUREFILE_DEFAULT_VALUES_CONFIGMAP, "kube-system", values_file)
    os.remove(values_file)
    request_helmrelease_reconcile("azurefile-csi-driver", "kube-system")

def set_azurefile_helm_timeout():
    '''Set the HelmRelease timeout for a restart of the driver on the nodes there are now, one at a time (up to 3 minutes each).
    Returns it in minutes.'''

    _, _, desired, _ = get_azurefile_node_daemonset()
    minutes = max(15, 5 + 3 * desired)
    run_command(f"{kubectl} patch helmrelease azurefile-csi-driver -n kube-system --type merge --patch '{{\"spec\":{{\"timeout\":\"{minutes}m\"}}}}'")
    return minutes

def azurefile_nodes_to_replace():
    '''Nodes whose kubelet is still below the target minor'''

    output, _ = run_command(f"{kubectl} get nodes -o json")
    return [n["metadata"]["name"] for n in json.loads(output)["items"]
            if parse_k8s_minor(n["status"]["nodeInfo"]["kubeletVersion"]) < parse_k8s_minor(config["k8s_version"])]

def failed_azurefile_nodes():
    '''Nodes where the init container of csi-azurefile-node has failed twice or more: a single failure can be a network error'''

    output, _ = run_command(f"{kubectl} get pods -n kube-system -l app=csi-azurefile-node -o json", allow_errors=True)
    try:
        pods = json.loads(output).get("items", [])
    except (ValueError, TypeError):
        return []
    return [p["spec"].get("nodeName") for p in pods
            if any(not cs.get("ready") and cs.get("restartCount", 0) >= 2 for cs in p.get("status", {}).get("initContainerStatuses") or [])]

def wait_for_azurefile_aznfs(enabled, stall_minutes):
    '''Wait until every csi-azurefile-node pod runs with the value; the limit restarts when another pod is updated.
    Returns the reason it gave up, None if it converged.'''

    expected = "true" if enabled else "false"
    best = -1
    applied = False
    deadline = time.time() + stall_minutes * 60
    while time.time() < deadline:
        aznfs, updated, desired, complete = get_azurefile_node_daemonset()
        if applied and aznfs is not None and aznfs != expected:
            return "Flux rolled the change back"
        if aznfs == expected:
            applied = True
            if complete:
                return None
            failed = failed_azurefile_nodes() if enabled else []
            if failed:
                return f"the driver does not start on {', '.join(failed)}"
            if updated > best:
                best = updated
                deadline = time.time() + stall_minutes * 60
        time.sleep(10)
    return f"no progress for {stall_minutes}m"

def enable_azurefile_aznfs(dry_run):
    '''Azure, at the end of the run: turn the aznfs installation back on once every node has been replaced.
    The upgrade is already done, so nothing here stops it: if the driver does not start with aznfs, it is turned off again with a warning.'''

    try:
        # The chart phase of a dry-run does not write the value, so only the real run can rely on it
        pending = azurefile_aznfs_pending() if dry_run else azurefile_aznfs_value(AZUREFILE_DEFAULT_VALUES_CONFIGMAP) is not None
        if azurefile_aznfs_override() is not None or not pending:
            return
        print("[INFO] Enabling the aznfs installation of azurefile-csi-driver again:", end=" ", flush=True)
        if dry_run:
            print("DRY-RUN")
            return
        old_nodes = azurefile_nodes_to_replace()
        if old_nodes:
            print(f"SKIP (nodes below Kubernetes {config['k8s_version']}: {', '.join(old_nodes)}. Run the script again once they are replaced)")
            return
    except Exception as e:
        print(f"[WARN] The aznfs installation of azurefile-csi-driver was not enabled again: {e}. Run the script again to enable it")
        return

    minutes = 15
    try:
        minutes = set_azurefile_helm_timeout()
        # Written as true, not removed, until it is confirmed: a relaunch after an interruption finds it and starts over
        set_azurefile_aznfs_default_value(True)
        problem = wait_for_azurefile_aznfs(True, config["node_convergence_timeout"])
        if problem is None:
            wait_for_helmrelease_ready("azurefile-csi-driver", "kube-system")
            set_azurefile_aznfs_default_value(None)
            print("OK (verified on every node: INSTALL_AZNFS_MOUNT=true)")
            return
    except Exception as e:
        problem = str(e)
    print("FAILED")
    print(f"[WARN] azurefile-csi-driver with the aznfs installation: {problem}. Disabling it again; only NFS volumes with encryption in transit need it", flush=True)
    try:
        set_azurefile_aznfs_default_value(False)
        # Flux applies the new values when the failed Helm upgrade ends, at most after the HelmRelease timeout
        problem = wait_for_azurefile_aznfs(False, minutes + 10)
    except Exception as e:
        problem = str(e)
    if problem is None:
        print("[WARN] The aznfs installation stays disabled. Check that the node images have a valid Kubernetes apt key")
    else:
        print(f"[WARN] Could not confirm that azurefile-csi-driver is back ({problem}): check DaemonSet kube-system/csi-azurefile-node")

def update_tigera_operator_image_tag_value(values_file):
    '''Update tigera-operator calicoctl/controller image tags. Currently match the chart's
    own defaults exactly (verified live via `helm pull`) — kept as explicit pins so a future
    chart bump can't silently drift the version without us noticing.'''

    try:
        with open(values_file, 'r') as file:
            values = yaml.safe_load(file)

        values['calicoctl']['tag'] = TIGERA_OPERATOR_CALICOCTL_VERSION
        values['tigeraOperator']['version'] = TIGERA_OPERATOR_CONTROLLER_VERSION

        # Only the old blanket default is replaced: tolerations customised in the override ConfigMap are kept.
        current = values.get('tolerations')
        if current is None or sorted(current, key=lambda t: t.get('effect', '')) == TIGERA_OPERATOR_LEGACY_TOLERATIONS:
            values['tolerations'] = [dict(t) for t in TIGERA_OPERATOR_TOLERATIONS]
        # typha gets the same set unless already customised: operator v1.40.15 makes it tolerate every taint.
        typha_spec = values.setdefault('installation', {}).setdefault('typhaDeployment', {}).setdefault('spec', {}) \
            .setdefault('template', {}).setdefault('spec', {})
        if 'tolerations' not in typha_spec:
            typha_spec['tolerations'] = [dict(t) for t in TIGERA_OPERATOR_TOLERATIONS]

        # The chart defaults whisker/goldmane to true, so an upgrade from a chart older than
        # v3.30 installs them unasked; force both from the descriptor instead.
        observability_enabled = keos_cluster["spec"].get("calico", {}).get("observability_enabled", False)
        # setdefault, not assignment: the chart passes the sibling keys on as the CR spec.
        values.setdefault('whisker', {})['enabled'] = observability_enabled
        values.setdefault('goldmane', {})['enabled'] = observability_enabled

        # Apply ECR pull-through prefixes to registry fields.
        # The registry URL is stored separately from the image path in tigera values,
        # so string substitution in create_default_values() never matches — must be done here.
        if is_ecr_pull_through_enabled(keos_cluster):
            registry_url = get_keos_registry_url(keos_cluster)
            quay_registry = f"{registry_url}/quay"
            dockerhub_registry = f"{registry_url}/dockerhub"
            if values.get('tigeraOperator', {}).get('registry', '').startswith(registry_url) and \
               not values['tigeraOperator']['registry'].startswith(quay_registry):
                values['tigeraOperator']['registry'] = quay_registry
            if 'installation' in values:
                values['installation']['registry'] = quay_registry
                values['installation']['imagePath'] = 'calico'
            calico_image = values.get('calicoctl', {}).get('image', '')
            if calico_image.startswith(registry_url) and not calico_image.startswith(dockerhub_registry):
                values['calicoctl']['image'] = calico_image.replace(
                    f"{registry_url}/calico", f"{dockerhub_registry}/calico", 1)

        with open(values_file, 'w') as file:
            yaml.safe_dump(values, file, default_flow_style=False)

    except Exception as e:
        print(f"An error occurred: {e}")

def create_override_values_file(configmap_name, namespace, values_file):
    '''Write the current values of the override ConfigMap (empty if it does not exist), so the user's overrides survive the chart upgrade'''

    values, _ = run_command(f"{kubectl} -n {namespace} get configmap {configmap_name} --ignore-not-found -o jsonpath='{{.data.values\\.yaml}}'", allow_errors=True)
    with open(values_file, 'w') as file:
        file.write(values)

def create_configmap_from_values(configmap_name, namespace, values_file):
    '''Create a ConfigMap from values'''

    try:
        command = f"{kubectl} create configmap {configmap_name} -n {namespace} --from-file=values.yaml={values_file} --dry-run=client -o yaml | kubectl apply -f -"
        run_command(command)
    except Exception as e:
        raise e

def filter_installed_charts(charts):
    '''Remove not installed charts'''

    try:
        output, err = run_command(helm  + " list --all-namespaces --output json")
        charts_installed = json.loads(output)
        charts_installed_names = [chart["name"] for chart in charts_installed]

        charts_filtered = {
            chart_name: chart_data
            for chart_name, chart_data in charts.items()
            if chart_data.get("release_name", chart_name) in charts_installed_names
        }
        return charts_filtered
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error getting charts installed {e}.")
        raise e

def apply_chart_crds(chart_name, chart_version, repo_url, repo_schema, repo_username=None, repo_password=None, dry_run=False, values_files=None):
    '''Pull chart and apply CRDs — Helm upgrade never updates CRDs, must be done explicitly'''

    import tempfile
    import glob

    print(f"[INFO] Applying CRDs for {chart_name} {chart_version}:", end=" ", flush=True)
    with tempfile.TemporaryDirectory() as tmpdir:
        # Neither the registry login nor the actual chart pull run in dry-run — dry-run must
        # not depend on network/registry state. Prints the resolved pull command instead, so
        # the target repo (default or the one typed at the helm-repository prompt) is visible.
        if repo_schema == "oci":
            pull_cmd = f"{helm} pull {repo_url}/{chart_name} --version {chart_version} -d {tmpdir}"
        else:
            pull_cmd = f"{helm} pull {chart_name} --repo {repo_url} --version {chart_version} -d {tmpdir}"
            if repo_username and repo_password:
                pull_cmd += f" --username {shlex.quote(repo_username)} --password {shlex.quote(repo_password)}"

        if dry_run:
            print(f"DRY-RUN (would run: {redact_command(pull_cmd)})")
            return

        try:
            if repo_schema == "oci":
                registry = repo_url.replace("oci://", "").split("/")[0]
                if ".dkr.ecr." in registry:
                    region = registry.split(".")[3]
                    run_command(f"aws ecr get-login-password --region {region} | {helm} registry login {registry} --username AWS --password-stdin")
                elif ".azurecr.io" in registry:
                    acr_name = registry.split(".")[0]
                    run_command(
                        f"az acr login --name {acr_name} --expose-token --output tsv --query accessToken | "
                        f"{helm} registry login {registry} --username 00000000-0000-0000-0000-000000000000 --password-stdin"
                    )
                elif ".pkg.dev" in registry:
                    run_command(f"gcloud auth print-access-token | {helm} registry login {registry} --username oauth2accesstoken --password-stdin")
            run_command(pull_cmd)
        except Exception as e:
            print("FAILED")
            raise Exception(f"could not pull chart {chart_name} {chart_version} from {repo_url} to apply its CRDs: {e}") from e

        tarballs = glob.glob(f"{tmpdir}/*.tgz")
        if not tarballs:
            print("SKIP (no tarball found)")
            return

        tarball = tarballs[0]
        run_command(f"tar xzf {tarball} -C {tmpdir} {chart_name}/crds/ 2>/dev/null || true")

        crd_files = glob.glob(f"{tmpdir}/{chart_name}/crds/*.yaml")
        if not crd_files and values_files:
            # flux2 ships its CRDs as templates (installCRDs + <controller>.create), not under crds/
            values_args = " ".join(f"-f {v}" for v in values_files)
            rendered, _ = run_command(f"{helm} template {chart_name} {tarball} {values_args}")
            crds = [d for d in yaml.safe_load_all(rendered) if d and d.get("kind") == "CustomResourceDefinition"]
            if crds:
                crd_file = f"{tmpdir}/{chart_name}-crds.yaml"
                with open(crd_file, "w") as f:
                    yaml.safe_dump_all(crds, f)
                crd_files = [crd_file]
        if not crd_files:
            print("SKIP (no CRDs in chart)")
            return

        # Applying individual CRD files IS best-effort: a given CRD may have no real
        # schema change in this version, so a single kubectl apply failure here shouldn't
        # block the whole upgrade the way a missing/unreachable chart should.
        try:
            for crd_file in crd_files:
                run_command(f"{kubectl} apply -f {crd_file}")
            print("OK")
        except Exception as e:
            print(f"WARN ({e}) — continuing without CRD update")


def helmrelease_exists(release_name, namespace):
    '''Whether the HelmRelease exists (a release installed without Flux has none to suspend)'''

    _, err = run_command(f"{kubectl} get helmrelease {release_name} -n {namespace} -o name", allow_errors=True)
    return "NotFound" not in (err or "")

def set_helmrelease_suspend(release_name, namespace, suspend):
    '''Suspend/resume a HelmRelease. After suspending, wait until helm-controller has observed it, so no reconcile started before is still in flight'''

    patch = json.dumps({"spec": {"suspend": suspend}})
    run_command(f"{kubectl} patch helmrelease {release_name} -n {namespace} --type merge --patch '{patch}'")
    if not suspend or config["dry_run"]:
        return
    deadline = time.time() + 120
    while time.time() < deadline:
        output, _ = run_command(f"{kubectl} get helmrelease {release_name} -n {namespace} -o jsonpath='{{.metadata.generation}} {{.status.observedGeneration}}'", allow_errors=True)
        generations = output.split()
        if len(generations) == 2 and generations[0] == generations[1]:
            return
        time.sleep(2)
    print(f"(HelmRelease {namespace}/{release_name} suspend not observed after 120s: helm-controller not reconciling) ", end="", flush=True)

def helmrelease_is_suspended(release_name, namespace):
    '''Whether the HelmRelease has spec.suspend=true'''

    output, _ = run_command(f"{kubectl} get helmrelease {release_name} -n {namespace} -o jsonpath='{{.spec.suspend}}'", allow_errors=True)
    return output.strip() == "true"

def resume_leftover_helmrelease_suspend(release_name, namespace):
    '''Resume a HelmRelease left suspended by a run killed between suspend and resume'''

    if helmrelease_is_suspended(release_name, namespace):
        print(f"[WARN] HelmRelease {namespace}/{release_name} left suspended by an interrupted run: resuming")
        set_helmrelease_suspend(release_name, namespace, False)

def wait_for_helmrepository_ready(repo_name, namespace, timeout_seconds=300):
    '''Wait until source-controller has reconciled the latest HelmRepository spec (e.g. a new URL) and it is Ready'''

    if config["dry_run"]:
        return
    # An OCI HelmRepository has no index and reports no status: the HelmChart pulls the version itself
    repo_type, _ = run_command(f"{kubectl} get helmrepository {repo_name} -n {namespace} -o jsonpath='{{.spec.type}}'", allow_errors=True)
    if repo_type.strip() == "oci":
        return
    deadline = time.time() + timeout_seconds
    while True:
        output, _ = run_command(f"{kubectl} get helmrepository {repo_name} -n {namespace} -o jsonpath='{{.metadata.generation}} {{.status.observedGeneration}} {{.status.conditions[?(@.type==\"Ready\")].status}}'", allow_errors=True)
        fields = output.split()
        if len(fields) == 3 and fields[0] == fields[1] and fields[2] == "True":
            return
        if time.time() > deadline:
            raise Exception(f"HelmRepository {namespace}/{repo_name} not Ready with its latest spec after {timeout_seconds}s (generation/observedGeneration/Ready: {output})")
        time.sleep(3)

def check_helmrelease_chart_version(release_name, namespace, chart_version, timeout_seconds=900):
    '''Wait until the release Flux installed is the target chart version and Ready (a Ready read right after the resume can be the previous one)'''

    if config["dry_run"]:
        return
    deadline = time.time() + timeout_seconds
    while True:
        output, _ = run_command(f"{kubectl} get helmrelease {release_name} -n {namespace} -o jsonpath='{{.status.history[0].chartVersion}} {{.status.conditions[?(@.type==\"Ready\")].status}}'", allow_errors=True)
        fields = output.split()
        if len(fields) == 2 and fields[0] == chart_version and fields[1] == "True":
            return
        if time.time() > deadline:
            raise Exception(f"HelmRelease {namespace}/{release_name} not Ready with chart {chart_version} after {timeout_seconds}s (installed chart, Ready: {output})")
        time.sleep(5)

def wait_for_helmrelease_ready(release_name, namespace, timeout="15m"):
    '''Wait for a HelmRelease to report Ready=True, raising with the real status on failure'''

    command = f"{kubectl} wait helmrelease {release_name} -n {namespace} --for=condition=Ready --timeout={timeout}"
    try:
        run_command(command, retries=0)  # kubectl wait already has its own timeout/retry semantics
    except Exception as e:
        status_output, _ = run_command(
            f"{kubectl} get helmrelease {release_name} -n {namespace} -o jsonpath='{{.status.conditions}}'",
            allow_errors=True
        )
        raise Exception(f"HelmRelease {namespace}/{release_name} not Ready: {status_output}") from e

def check_release_pods_healthy(chart_name, release_name, namespace, timeout_seconds=None, poll_interval=5):
    '''Best-effort check that the release's pods are actually healthy, not just Ready in Flux.
    Retries for up to timeout_seconds — a rollout in progress can transiently look unhealthy.
    In --dry-run nothing is actually rolling out, so the retry budget shrinks accordingly.'''
    if timeout_seconds is None:
        timeout_seconds = DRY_RUN_POD_HEALTH_TIMEOUT_SECONDS if config["dry_run"] else 300

    def get_pods():
        for selector in (f"app.kubernetes.io/instance={release_name}", f"app.kubernetes.io/name={chart_name}", f"k8s-app={chart_name}"):
            pods_json, _ = run_command(f"{kubectl} get pods -n {namespace} -l {selector} -o json", allow_errors=True)
            if pods_json:
                try:
                    pods = json.loads(pods_json).get("items", [])
                except Exception:
                    pods = []
                if pods:
                    return pods
        return []

    def evaluate(pods):
        unhealthy = []
        for pod in pods:
            pod_name = pod["metadata"]["name"]
            phase = pod.get("status", {}).get("phase")
            container_statuses = pod.get("status", {}).get("containerStatuses", [])
            bad_reasons = [
                cs["state"]["waiting"]["reason"]
                for cs in container_statuses
                if "waiting" in cs.get("state", {}) and cs["state"]["waiting"].get("reason") in
                   ("CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "CreateContainerConfigError")
            ]
            all_ready = all(cs.get("ready", False) for cs in container_statuses) if container_statuses else False
            if phase not in ("Running", "Succeeded") or bad_reasons or not all_ready:
                unhealthy.append((pod_name, phase, bad_reasons))
        return unhealthy

    pods = get_pods()
    if not pods:
        print(f"(pod health check skipped for {release_name}: no pods matched known labels)", end=" ")
        return

    elapsed = 0
    unhealthy = evaluate(pods)
    while unhealthy and elapsed < timeout_seconds:
        time.sleep(poll_interval)
        elapsed += poll_interval
        pods = get_pods() or pods
        unhealthy = evaluate(pods)

    if unhealthy:
        details = []
        for pod_name, phase, bad_reasons in unhealthy:
            describe_output, _ = run_command(f"{kubectl} describe pod {pod_name} -n {namespace}", allow_errors=True)
            details.append(f"--- {pod_name} (phase={phase}, reasons={bad_reasons}) ---\n{describe_output[-1500:]}")
        raise Exception(f"{len(unhealthy)} unhealthy pod(s) for release {release_name} after {timeout_seconds}s:\n" + "\n".join(details))

def upgrade_chart(chart_name, chart_data):
    '''Update chart HelmRelease'''
    chart_repo = chart_data["repo"]
    chart_version = chart_data["version"]
    chart_namespace = chart_data["namespace"]

    release_name = chart_data.get("release_name", chart_name)
    if chart_name == "flux2":
        release_name = "flux"
    # A second release of a chart (cluster-autoscaler-aws) reuses the HelmRepository of the first one
    chart = chart_data.get("chart", chart_name)
    repo_name = chart if chart != chart_name else release_name
    repo_schema = "default"
    repo_username = ""
    repo_password = ""
    repo_auth_required = False
    repo_url = chart_repo

    if chart_name == "cluster-operator" or private_helm_repo:
        repo_name = "keos"
        # In dry-run the KeosCluster is never patched, so read the value the operator typed.
        repo_url = config.get("helm_repository_override") or keos_cluster["spec"]["helm_repository"]["url"]
        if "auth_required" in keos_cluster["spec"]["helm_repository"]:
            if keos_cluster["spec"]["helm_repository"]["auth_required"]:
                if "user" in vault_secrets_data["secrets"]["helm_repository"] and "pass" in vault_secrets_data["secrets"]["helm_repository"]:
                    if helm_credentials_for_other_cloud_host(vault_secrets_data["secrets"]["helm_repository"].get("url", ""), repo_url,
                                                             keos_cluster["spec"]["helm_repository"].get("type", "")):
                        print(f"[INFO] Helm repository credentials in the secrets file are for another host: {repo_url} authenticates through the HelmRepository provider")
                    else:
                        repo_auth_required= True
                        repo_username = vault_secrets_data["secrets"]["helm_repository"]["user"]
                        repo_password = vault_secrets_data["secrets"]["helm_repository"]["pass"]
                else:
                    print("[ERROR] Helm repository credentials not found in secrets file")
                    sys.exit(1)
        if urlparse(repo_url).scheme == "oci":
            repo_schema = "oci"

    default_values_file = f"/tmp/{release_name}_default_values.yaml"
    override_values_file = f"/tmp/{release_name}_override_values.yaml"

    # Cleanup function for temp files
    def cleanup_temp_files():
        for temp_file in [default_values_file, override_values_file]:
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except Exception:
                    pass

    suspended = False
    try:
        if release_name == CLUSTER_AUTOSCALER_AWS_RELEASE:
            write_cluster_autoscaler_aws_values(default_values_file)
        else:
            create_default_values(release_name, chart_namespace, default_values_file, provider)
        if release_name == "cluster-operator":
            update_cluster_operator_image_tag_value(default_values_file, cluster_operator_version)
        elif release_name == "tigera-operator":
            update_tigera_operator_image_tag_value(default_values_file)
        elif release_name == "flux":
            update_flux_image_tag_values(default_values_file)
        elif release_name == "cluster-autoscaler" and provider in ("aws", "azure"):
            update_cluster_autoscaler_image_tag_value(default_values_file)
        elif release_name == "cloud-provider-azure" and provider == "azure":
            update_cloud_provider_azure_image_tag_value(default_values_file)
        elif release_name == "azuredisk-csi-driver" and provider == "azure":
            update_azuredisk_csi_driver_image_tag_value(default_values_file)
        elif release_name == "azurefile-csi-driver" and provider == "azure":
            update_azurefile_csi_driver_image_tag_value(default_values_file)

        create_override_values_file(f"02-{release_name}-helm-chart-override-values", chart_namespace, override_values_file)

        # New CRDs first: the target controllers cannot start on the old ones. Also before the values ConfigMaps and the
        # HelmRelease are touched: if the chart cannot be pulled, the cluster must stay as it was (a failure after the
        # ConfigMaps are written resumes the HelmRelease and Flux rolls the old chart with the new values)
        if chart_name == "flux2":
            apply_chart_crds(chart_name, chart_version, repo_url, repo_schema, repo_username, repo_password, config["dry_run"],
                             values_files=[default_values_file, override_values_file])
        elif chart_name == "cluster-operator":
            apply_chart_crds(chart_name, chart_version, repo_url, repo_schema, repo_username, repo_password, config["dry_run"])
        # Suspended while values and version change: a reconcile in between would run the old chart with the new values
        suspended = helmrelease_exists(release_name, chart_namespace)
        # --dry-run cannot resume a suspend left by an interrupted run, and a suspended HelmRelease never gets Ready
        dry_run_leftover_suspend = config["dry_run"] and suspended and helmrelease_is_suspended(release_name, chart_namespace)
        if suspended:
            set_helmrelease_suspend(release_name, chart_namespace, True)

        create_configmap_from_values(f"00-{release_name}-helm-chart-default-values", chart_namespace, default_values_file)
        create_configmap_from_values(f"02-{release_name}-helm-chart-override-values", chart_namespace, override_values_file)

        helm_repo_data = {
            'repository_name': repo_name,
            'namespace': chart_namespace,
            'interval': '10m',
            'repository_url': repo_url,
            'schema': repo_schema,
            'provider': provider,
            'auth_required': repo_auth_required,
            'username': repo_username,
            'password': repo_password
        }

        helm_release_data = {
            'ReleaseName': release_name,
            'ChartName': chart,
            'ChartNamespace': chart_namespace,
            'ChartVersion': chart_version,
            'ChartRepoRef': repo_name,
            'HelmReleaseSourceInterval': '1m',
            'HelmReleaseInterval': '1m',
            'HelmReleaseRetries': 3,
            'HelmReleaseTimeout': compute_helm_release_timeout()
        }

        helmrepository_yaml = helmrepository_template.render(helm_repo_data)
        helmrelease_yaml = helmrelease_template.render(helm_release_data)

        repository_file = f'/tmp/{release_name}_helmrepository.yaml'
        release_file = f'/tmp/{release_name}_helmrelease.yaml'

        with open(repository_file, 'w') as f:
            f.write(helmrepository_yaml)

        with open(release_file, 'w') as f:
            f.write(helmrelease_yaml)

        # We need to use --server-side and --force-conflicts flags to avoid metadata.resourceVersion conflicts
        run_command(f"{kubectl} apply -f {repository_file} --server-side --force-conflicts")
        # helm-controller uses a Ready HelmChart artifact without checking its version: the index must already list the target chart
        wait_for_helmrepository_ready(repo_name, "kube-system")
        run_command(f"{kubectl} apply -f {release_file} -n {chart_namespace} --server-side --force-conflicts")
        if suspended:
            set_helmrelease_suspend(release_name, chart_namespace, False)

        # cluster-operator has its own dedicated wait right after upgrade_charts() returns
        if dry_run_leftover_suspend:
            print(f"(HelmRelease {chart_namespace}/{release_name} left suspended by an interrupted run: the real run resumes it, Ready wait skipped) ", end="", flush=True)
        elif config["dry_run"] and not suspended:
            print(f"(HelmRelease {chart_namespace}/{release_name} does not exist yet: the real run creates it, Ready wait skipped) ", end="", flush=True)
        elif chart_name != "cluster-operator":
            wait_for_helmrelease_ready(release_name, chart_namespace, timeout=compute_helm_release_timeout())
            check_helmrelease_chart_version(release_name, chart_namespace, chart_version)
            check_release_pods_healthy(chart_name, release_name, chart_namespace)

        print("OK")
        if release_name == "azurefile-csi-driver" and provider == "azure":
            report_azurefile_aznfs()

        # Cleanup temp files after successful apply
        cleanup_temp_files()
        if os.path.exists(repository_file):
            os.remove(repository_file)
        if os.path.exists(release_file):
            os.remove(release_file)

    except Exception as e:
        cleanup_temp_files()
        if suspended:
            try:
                set_helmrelease_suspend(release_name, chart_namespace, False)
            except Exception as resume_error:
                print(f"[WARN] Could not resume HelmRelease {chart_namespace}/{release_name}: {resume_error}")
        raise e

def print_planned_changes(charts, provider):
    '''Print current (live, queried from the cluster) vs target versions before applying any change.

    Returns (chart_current_versions, provider_current_versions) so callers can skip
    components that are already at their target version.
    '''

    print("[INFO] Planned changes:")

    installed_versions = {}
    try:
        installed_output, _ = run_command(f"{helm} list --all-namespaces --output json", allow_errors=True)
        if installed_output:
            for release in json.loads(installed_output):
                installed_versions[release["name"]] = release.get("chart", "")
    except Exception:
        pass

    chart_current_versions = {}
    for chart_name, chart_data in charts.items():
        release_name = "flux" if chart_name == "flux2" else chart_name
        chart_field = installed_versions.get(release_name, "")
        # helm's "chart" field is "<chartname>-<version>" — strip the chart name prefix
        current = chart_field[len(chart_name) + 1:] if chart_field.startswith(f"{chart_name}-") else "unknown"
        chart_current_versions[chart_name] = current
        print(f"    {chart_name}: {current} -> {chart_data['version']}")

    provider_deployments = [("capi-system", "capi-controller-manager", CAPI)]
    if provider == "aws":
        provider_deployments.append(("capa-system", "capa-controller-manager", CAPA))
    elif provider == "gcp":
        provider_deployments.append(("capg-system", "capg-controller-manager", CAPG))
    elif provider == "azure":
        provider_deployments.append(("capi-kubeadm-bootstrap-system", "capi-kubeadm-bootstrap-controller-manager", CAPI_KUBEADM_BOOTSTRAP))
        provider_deployments.append(("capi-kubeadm-control-plane-system", "capi-kubeadm-control-plane-controller-manager", CAPI_KUBEADM_CONTROL_PLANE))
        provider_deployments.append(("capz-system", "capz-controller-manager", CAPZ))

    provider_current_versions = {}
    for namespace, deploy, target_version in provider_deployments:
        image, _ = run_command(
            f"{kubectl} -n {namespace} get deploy {deploy} -o jsonpath='{{.spec.template.spec.containers[?(@.name==\"manager\")].image}}'",
            allow_errors=True
        )
        current_version = image.rsplit(":", 1)[-1] if image and ":" in image else "unknown"
        provider_current_versions[deploy] = current_version
        print(f"    {deploy}: {current_version} -> {target_version}")

    return chart_current_versions, provider_current_versions

def upgrade_charts(charts, chart_current_versions=None):
    '''Update the charts, skipping ones already at target version (Flux's HelmRelease
    reconciliation is idempotent — verified live, re-running an unchanged chart creates no new revision).'''

    chart_current_versions = chart_current_versions or {}
    # cluster-autoscaler/tigera-operator/flux2 carry a values-level image tag override, azuredisk-csi-driver its sidecar tags, and
    # azurefile-csi-driver its image tags and controller tolerations, independent of the chart version — skipping them would also
    # skip re-applying that override. Never skip these.
    never_skip = {"cluster-autoscaler", "tigera-operator", "flux2", "azuredisk-csi-driver", "azurefile-csi-driver"}
    if is_ecr_pull_through_enabled(keos_cluster) or is_private_registry_enabled(cluster_config):
        # create_default_values() rewrites image paths for pull-through and moves them to the keos
        # registry — an already-matching chart would otherwise SKIP and keep its old paths forever.
        never_skip = set(charts.keys())
    # flux2 first: every other HelmRelease needs a working helm-controller
    if "flux2" in charts:
        charts = {"flux2": charts["flux2"], **{k: v for k, v in charts.items() if k != "flux2"}}
    try:
        print(f"[INFO] Updating charts versions:")
        for chart_name, chart_data in charts.items():
            chart_version = chart_data["version"]
            if chart_name not in never_skip and chart_current_versions.get(chart_name) == chart_version:
                print(f"[INFO] Chart {chart_name} already at version {chart_version}: SKIP")
                # A run killed between suspend and resume leaves spec.suspend=true; upgrade_chart() clears it for the rest
                resume_leftover_helmrelease_suspend(chart_data.get("release_name", chart_name), chart_data["namespace"])
                continue
            print(f"[INFO] Updating chart {chart_name} to version {chart_version}:", end =" ", flush=True)
            upgrade_chart(chart_name, chart_data)
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error updating chart: {e}")
        raise e

def stop_keoscluster_controller():
    '''Stop the KEOSCluster controller'''

    try:
        print("[INFO] Stopping keoscluster-controller-manager deployment:", end =" ", flush=True)
        run_command(f"{kubectl} scale deployment -n kube-system keoscluster-controller-manager --replicas=0")

        if config["dry_run"]:
            print("DRY-RUN")
            return

        # Wait until pods actually terminate before touching CRDs/providers live
        deadline = time.time() + 120
        while time.time() < deadline:
            pods, _ = run_command(
                f"{kubectl} get pods -n kube-system -l app.kubernetes.io/name=keoscluster-controller-manager --no-headers",
                allow_errors=True
            )
            if not pods.strip():
                break
            time.sleep(5)
        else:
            raise Exception("keoscluster-controller-manager pods still present after scale-down timeout")

        print("OK")
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error stopping the KEOSCluster controller: {e}")
        raise e

def disable_keoscluster_webhooks():
    '''Disable the KEOSCluster webhooks'''

    try:
        backup_keoscluster_webhooks()
        print("[INFO] Disabling KEOSCluster webhooks:", end =" ", flush=True)

        _, err = run_command(f"{kubectl} delete validatingwebhookconfiguration keoscluster-validating-webhook-configuration", allow_errors=True)
        if err and "NotFound" not in err:
            raise Exception(f"Failed to delete validatingwebhookconfiguration: {err}")

        _, err = run_command(f"{kubectl} delete mutatingwebhookconfiguration keoscluster-mutating-webhook-configuration", allow_errors=True)
        if err and "NotFound" not in err:
            raise Exception(f"Failed to delete mutatingwebhookconfiguration: {err}")

        print("OK")
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error disabling KEOSCluster webhooks: {e}")
        raise e

def backup_keoscluster_webhooks():
    '''Backup the KEOSCluster webhooks'''

    backup_file = backup_dir + "/cluster-operator/keoscluster-webhooks.yaml"
    try:
        if not os.path.exists(os.path.dirname(backup_file)):
            os.makedirs(os.path.dirname(backup_file))
        print("[INFO] Backing up KEOSCluster webhook configurations:", end =" ", flush=True)

        manifest, _ = run_command(f"{helm} get manifest -n kube-system cluster-operator")  # check exit code before piping to yq

        yq_result = subprocess.run(
            ["yq", 'select(.kind == "ValidatingWebhookConfiguration" or .kind == "MutatingWebhookConfiguration")'],
            input=manifest, capture_output=True, text=True
        )
        if yq_result.returncode != 0:
            raise Exception(f"yq filtering failed: {yq_result.stderr}")

        with open(backup_file, 'w') as f:
            f.write(yq_result.stdout)

        expected_kinds = ["ValidatingWebhookConfiguration", "MutatingWebhookConfiguration"]
        missing = [k for k in expected_kinds if f"kind: {k}" not in yq_result.stdout]
        if missing:
            raise Exception(f"Backup file is missing expected webhook kind(s): {', '.join(missing)}")

        print("OK")
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error backing up KEOSCluster webhooks: {e}")
        raise e

def update_clusterconfig(cluster_config, charts, provider, cluster_operator_version):
    '''Update the clusterconfig'''

    try:
        print("[INFO] Updating clusterconfig:", end =" ", flush=True)

        clusterconfig_name = cluster_config["metadata"]["name"]
        clusterconfig_namespace = cluster_config["metadata"]["namespace"]

        # ------------------------------------------------------------------
        # Update cluster-operator
        # ------------------------------------------------------------------
        cluster_config["spec"]["cluster_operator_version"] = cluster_operator_version
        cluster_config["spec"]["cluster_operator_image_version"] = cluster_operator_version
        cluster_config["spec"]["private_registry"] = is_private_registry_enabled(cluster_config)
        cluster_config["spec"]["private_helm_repo"] = is_private_helm_repo_enabled(cluster_config)

        # ------------------------------------------------------------------
        # Update CAPX (Cluster API providers)
        # ------------------------------------------------------------------
        if "capx" not in cluster_config["spec"]:
            cluster_config["spec"]["capx"] = {}

        # Always update CAPI
        cluster_config["spec"]["capx"]["capi_version"] = CAPI

        if provider == "aws":
            cluster_config["spec"]["capx"]["capa_version"] = CAPA
            cluster_config["spec"]["capx"]["capa_image_version"] = CAPA

        elif provider == "gcp":
            cluster_config["spec"]["capx"]["capg_version"] = CAPG
            cluster_config["spec"]["capx"]["capg_image_version"] = CAPG

        elif provider == "azure":
            cluster_config["spec"]["capx"]["capz_version"] = CAPZ
            cluster_config["spec"]["capx"]["capz_image_version"] = CAPZ

        # ------------------------------------------------------------------
        # Update Helm charts list
        # ------------------------------------------------------------------
        cluster_config["spec"]["charts"] = []
        for chart_name, chart_data in charts.items():
            cluster_config["spec"]["charts"].append({
                "name": chart_name,
                "version": chart_data["version"]
            })

        # ------------------------------------------------------------------
        # Patch ClusterConfig
        # ------------------------------------------------------------------
        clusterconfig_json = json.dumps(cluster_config)
        command = (
            f"{kubectl} patch clusterconfig {clusterconfig_name} "
            f"-n {clusterconfig_namespace} --type merge -p '{clusterconfig_json}'"
        )

        run_command(command)

        print("OK")

    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error updating the clusterconfig: {e}")
        raise e

def private_provider_repositories(registry_url, provider, pull_through=False):
    '''Private-mode image repository (clusterctl "repository": the image path without its last segment) of each
    CAPI provider Deployment; the clusterctl config and the upgrade skip check both read it.'''

    k8s_prefix = "k8s/" if pull_through else ""
    repositories = {"capi-controller-manager": f"{registry_url}/{k8s_prefix}cluster-api"}
    if provider == "aws":
        repositories["capa-controller-manager"] = f"{registry_url}/{k8s_prefix}cluster-api-aws"
    elif provider == "gcp":
        repositories["capg-controller-manager"] = f"{registry_url}/stratio"
    elif provider == "azure":
        repositories["capi-kubeadm-bootstrap-controller-manager"] = f"{registry_url}/{k8s_prefix}cluster-api"
        repositories["capi-kubeadm-control-plane-controller-manager"] = f"{registry_url}/{k8s_prefix}cluster-api"
        repositories["capz-controller-manager"] = f"{registry_url}/cluster-api-azure"
    return repositories

def create_clusterctl_config_for_private_registry(registry_url, provider, pull_through=False):
    """Create or update clusterctl config file to use private registry"""
    print("[INFO] Configuring clusterctl for private registry:", end=" ", flush=True)

    config_dir = os.path.expanduser("~/.cluster-api")
    config_file = os.path.join(config_dir, "clusterctl.yaml")

    # Create config directory if it doesn't exist
    os.makedirs(config_dir, exist_ok=True)

    # Read existing config or create new one
    config_data = {}
    if os.path.exists(config_file):
        # Backup existing config
        backup_file = config_file + ".backup-" + datetime.now().strftime("%Y%m%d-%H%M%S")
        run_command(f"cp {config_file} {backup_file}", allow_errors=True)
        print(f"\n[DEBUG] Backed up existing config to {backup_file}")

        # Load existing config
        with open(config_file, 'r') as f:
            config_data = yaml.safe_load(f) or {}
        print(f"[DEBUG] Loaded existing clusterctl config")

    # Update images section for private registry
    if 'images' not in config_data:
        config_data['images'] = {}

    quay_prefix = "quay/" if pull_through else ""
    repositories = private_provider_repositories(registry_url, provider, pull_through)

    # Align the image overrides with the original installation logic.
    config_data['images']['cluster-api'] = {
        'repository': repositories["capi-controller-manager"],
        'tag': CAPI,
    }
    config_data['images']['bootstrap-kubeadm'] = {
        'repository': repositories["capi-controller-manager"],
        'tag': CAPI,
    }
    config_data['images']['control-plane-kubeadm'] = {
        'repository': repositories["capi-controller-manager"],
        'tag': CAPI,
    }
    config_data['images']['cert-manager'] = {
        'repository': f"{registry_url}/{quay_prefix}jetstack"
    }

    if provider == "aws":
        config_data['images']['infrastructure-aws'] = {
            'repository': repositories["capa-controller-manager"],
            'tag': CAPA,
        }
    elif provider == "gcp":
        config_data['images']['infrastructure-gcp'] = {
            'repository': repositories["capg-controller-manager"],
            'tag': CAPG,
        }
    elif provider == "azure":
        config_data['images']['infrastructure-azure/cluster-api-azure-controller'] = {
            'repository': repositories["capz-controller-manager"],
            'tag': CAPZ,
        }
        config_data['images']['infrastructure-azure/azureserviceoperator'] = {
            'repository': f"{registry_url}/k8s"
        }
        config_data['images']['infrastructure-azure/kube-rbac-proxy'] = {
            'repository': f"{registry_url}/kubebuilder"
        }
        config_data['images']['infrastructure-azure/nmi'] = {
            'repository': f"{registry_url}/oss/azure/aad-pod-identity"
        }

    # Write updated configuration
    with open(config_file, 'w') as f:
        yaml.safe_dump(config_data, f, default_flow_style=False, sort_keys=False)

    print("OK")
    print(f"[DEBUG] Updated clusterctl config at {config_file}")
    print(f"[DEBUG] Images will be pulled from private registry: {registry_url}")

    if provider == "gcp":
        # GCP local manifests need additional image rewrites beyond clusterctl overrides.
        patch_local_repository_manifests(config_dir, registry_url)

def patch_local_repository_manifests(config_dir, registry_url):
    """Patch local repository YAML manifests to use private registry"""
    print("[INFO] Patching local repository manifests:", end=" ", flush=True)

    local_repo = os.path.join(config_dir, "local-repository")
    if not os.path.exists(local_repo):
        print("SKIP (no local repository found)")
        return

    patched_count = 0
    total_replacements = 0

    for root, _, files in os.walk(local_repo):
        for file in files:
            if file.endswith(".yaml"):
                filepath = os.path.join(root, file)
                try:
                    with open(filepath, 'r') as f:
                        content = f.read()

                    # Replace registry.k8s.io with private registry
                    # This regex captures the full image path
                    original_content = content
                    new_content, count = re.subn(
                        r'registry\.k8s\.io/([^\s:"\']+)',
                        f'{registry_url}/stratio/\\1',
                        content
                    )
                    # Fix CAPG manifest that uses e2e image tag
                    new_content, gcp_count = re.subn(
                        r'gcr\.io/k8s-staging-cluster-api-gcp/cluster-api-gcp-controller:[^\s"\']+',
                        f'{registry_url}/stratio/cluster-api-gcp-controller:{CAPG}',
                        new_content
                    )
                    count += gcp_count
                    # Only write if changes were made
                    if new_content != original_content:
                        with open(filepath, 'w') as f:
                            f.write(new_content)
                        patched_count += 1
                        total_replacements += count
                        print(f"\n[DEBUG] Patched {filepath}: {count} replacements", flush=True)
                except Exception as e:
                    print(f"\n[WARN] Failed to patch {filepath}: {e}")

    print(f"\nOK ({patched_count} files patched, {total_replacements} total replacements)")

def patch_gcp_crd_conversion_webhook(config_dir):
    """Remove conversion webhook from GCP CRDs in local repository to avoid caBundle errors"""
    print("[INFO] Removing conversion webhooks from GCP CRDs:", end=" ", flush=True)

    gcp_repo = os.path.join(config_dir, "local-repository", "infrastructure-gcp")
    if not os.path.exists(gcp_repo):
        print("SKIP (no GCP repository found)")
        return

    patched_files = []
    patched_crds = 0

    for root, _, files in os.walk(gcp_repo):
        for file in files:
            if file.endswith(".yaml"):
                filepath = os.path.join(root, file)
                try:
                    with open(filepath, 'r') as f:
                        content = f.read()

                    yaml_parser = YAML()
                    yaml_parser.preserve_quotes = True
                    yaml_parser.width = 4096

                    documents = list(yaml_parser.load_all(content))
                    modified = False

                    for doc in documents:
                        if doc and doc.get('kind') == 'CustomResourceDefinition':
                            crd_name = doc.get('metadata', {}).get('name', '')
                            if crd_name in CAPG_CRDS:
                                if 'spec' in doc and 'conversion' in doc['spec']:
                                    del doc['spec']['conversion']
                                    modified = True
                                    patched_crds += 1
                                    print(f"\n[DEBUG] Removed conversion from {crd_name} in {filepath}", flush=True)

                        # Fallback: if conversion block still exists but empty/partial, force strategy None
                        if doc and doc.get('kind') == 'CustomResourceDefinition':
                            crd_name = doc.get('metadata', {}).get('name', '')
                            if crd_name in CAPG_CRDS:
                                if 'spec' in doc and 'conversion' in doc['spec']:
                                    doc['spec']['conversion'] = {"strategy": "None"}
                                    modified = True
                                    print(f"\n[DEBUG] Forced conversion.strategy=None for {crd_name} in {filepath}", flush=True)

                    if modified:
                        output = StringIO()
                        yaml_parser.dump_all(documents, output)
                        with open(filepath, 'w') as f:
                            f.write(output.getvalue())
                        patched_files.append(filepath)

                except Exception as e:
                    print(f"\n[WARN] Failed to patch CRD in {filepath}: {e}")

    if patched_files:
        print(f"\nOK ({len(patched_files)} files patched, {patched_crds} CRDs patched)")
    else:
        print("OK (no CRDs needed patching)")

def patch_clusterctl_images(registry_url):
    '''Patch Cluster API provider image references to use a private registry'''
    print("[INFO] Patching Cluster API provider images for private registry:", end=" ", flush=True)

    repo_base = os.environ.get("CAPI_REPO")
    if not repo_base:
        print("SKIP (CAPI_REPO not set)")
        return

    for root, _, files in os.walk(repo_base):
        for file in files:
            if file.endswith(".yaml"):
                filepath = os.path.join(root, file)

                with open(filepath, "r") as f:
                    content = f.read()

                content = re.sub(
                    r"registry\.k8s\.io",
                    registry_url,
                    content
                )

                with open(filepath, "w") as f:
                    f.write(content)

    print("OK")

def release_cert_manager_from_clusterctl(dry_run):
    '''Remove the clusterctl ownership label/annotation from cert-manager objects when the cert-manager HelmRelease manages it'''

    # clusterctl upgrade replaces cert-manager whenever it finds objects labelled core=cert-manager in these namespaces,
    # judging the version by its own annotation, not the running one (cluster-api v1.10.10 cert_manager.go:60,246-296,336-391).
    label = "clusterctl.cluster.x-k8s.io/core"
    annotation = "certmanager.clusterctl.cluster.x-k8s.io/version"
    print("[INFO] Releasing the Helm-managed cert-manager from clusterctl:", end=" ", flush=True)
    helmrelease, _ = run_command(f"{kubectl} -n cert-manager get helmrelease cert-manager --ignore-not-found -o name", allow_errors=True)
    if not helmrelease.strip():
        print("SKIP (no cert-manager HelmRelease)")
        return
    objs = []
    for ns in ["cert-manager", "kube-system"]:
        out, _ = run_command(f"{kubectl} -n {ns} get all,sa,role,rolebinding,secret,configmap -l {label}=cert-manager -o name", allow_errors=True)
        objs += [(ns, o) for o in out.split()]
    out, _ = run_command(f"{kubectl} get clusterrole,clusterrolebinding,crd,mutatingwebhookconfiguration,validatingwebhookconfiguration -l {label}=cert-manager -o name", allow_errors=True)
    objs += [(None, o) for o in out.split()]
    if not objs:
        print("SKIP (no clusterctl-labelled objects)")
        return
    if dry_run:
        print(f"DRY-RUN ({len(objs)} objects)")
        return
    for ns, obj in objs:
        ns_flag = f"-n {ns} " if ns else ""
        execute_command(f"{kubectl} {ns_flag}label {obj} {label}-", False, False)
        execute_command(f"{kubectl} {ns_flag}annotate {obj} {annotation}-", False, False)
    print(f"OK ({len(objs)} objects)")

def upgrade_cluster_api_providers(provider, provider_current_versions=None, expected_repositories=None):
    '''Upgrade CAPI providers via clusterctl, which recreates every Deployment even at target version (upgrader.go
    doUpgrade() only skips on NextVersion==""): skip when at target and, with expected_repositories, on those repositories.'''

    provider_current_versions = provider_current_versions or {}

    target_versions = {"capi-controller-manager": CAPI}
    if provider == "aws":
        target_versions["capa-controller-manager"] = CAPA
    elif provider == "gcp":
        target_versions["capg-controller-manager"] = CAPG
    elif provider == "azure":
        target_versions["capz-controller-manager"] = CAPZ
        target_versions["capi-kubeadm-bootstrap-controller-manager"] = CAPI_KUBEADM_BOOTSTRAP
        target_versions["capi-kubeadm-control-plane-controller-manager"] = CAPI_KUBEADM_CONTROL_PLANE

    at_target = bool(provider_current_versions) and all(
        provider_current_versions.get(deploy) == target for deploy, target in target_versions.items()
    )
    if at_target and expected_repositories:
        elsewhere = []
        for deploy, repository in expected_repositories.items():
            image, _ = run_command(
                f"{kubectl} -n {deploy.replace('-controller-manager', '-system')} get deploy {deploy} "
                f"-o jsonpath='{{.spec.template.spec.containers[?(@.name==\"manager\")].image}}'",
                allow_errors=True
            )
            # clusterctl's "repository" is the image path without its last segment (the image name).
            current = image.strip().split("@")[0].rsplit(":", 1)[0].rsplit("/", 1)[0] if image.strip() else "unknown"
            if current != repository:
                elsewhere.append(f"{deploy} on {current}, expected {repository}")
        if elsewhere:
            print("[INFO] Cluster API providers at target versions but not on the private registry: " + "; ".join(elsewhere))
            at_target = False
    if at_target:
        print("[INFO] Upgrading Cluster API providers: already at target versions: SKIP")
        return

    release_cert_manager_from_clusterctl(config["dry_run"])

    print("[INFO] Upgrading Cluster API providers:", end=" ", flush=True)

    command = (
        f"{env_vars} clusterctl upgrade apply "
        f"--kubeconfig {kubeconfig} "
        f"--core cluster-api:{CAPI} "
    )

    # Bootstrap and control-plane providers are only needed for unmanaged clusters (Azure VMs).
    # EKS and GKE manage the control plane themselves, so these providers are not upgraded.
    if provider == "azure":
        command += (
            f"--bootstrap kubeadm:{CAPI_KUBEADM_BOOTSTRAP} "
            f"--control-plane kubeadm:{CAPI_KUBEADM_CONTROL_PLANE} "
        )

    if provider == "aws":
        command += f"--infrastructure aws:{CAPA} "
    elif provider == "azure":
        command += f"--infrastructure azure:{CAPZ} "
    elif provider == "gcp":
        command += f"--infrastructure gcp:{CAPG} "

    command += "--wait-providers"

    safe_command = redact_command(command)
    print(f"\n[DEBUG] Full clusterctl command: {safe_command}", flush=True)

    run_command(command)

    print("OK")

def restore_capi_capx_ha_replicas(provider):
    '''Restore the HA replicas (2) and priorityClassName that clusterctl upgrade drops from the CAPI/CAPX Deployments. Idempotent.'''
    print("[INFO] Restoring CAPI/CAPX HA replicas and priorityClassName:", end=" ", flush=True)

    deployments = [("capi-system", "capi-controller-manager")]
    if provider == "aws":
        deployments.append(("capa-system", "capa-controller-manager"))
    elif provider == "gcp":
        deployments.append(("capg-system", "capg-controller-manager"))
    elif provider == "azure":
        deployments.append(("capz-system", "capz-controller-manager"))
        deployments.append(("capi-kubeadm-bootstrap-system", "capi-kubeadm-bootstrap-controller-manager"))
        deployments.append(("capi-kubeadm-control-plane-system", "capi-kubeadm-control-plane-controller-manager"))

    try:
        for namespace, deploy in deployments:
            priority_class, _ = run_command(f"{kubectl} -n {namespace} get deploy {deploy} -o jsonpath='{{.spec.template.spec.priorityClassName}}'")
            if priority_class.strip() != "system-node-critical":
                run_command(f"{kubectl} -n {namespace} patch deploy {deploy} --type=merge "
                            "-p '{\"spec\": {\"template\": {\"spec\": {\"priorityClassName\": \"system-node-critical\"}}}}'")
            run_command(f"{kubectl} -n {namespace} scale deploy {deploy} --replicas 2")
            run_command(f"{kubectl} -n {namespace} rollout status deploy {deploy} --timeout 90s")
        print("OK")
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error restoring CAPI/CAPX HA replicas: {e}")
        raise e

def parse_k8s_minor(version):
    '''Extract (major, minor) as ints from a k8s version string like "v1.32.0" or "1.32".'''

    match = re.match(r'v?(\d+)\.(\d+)', version)
    if not match:
        raise ValueError(f"Cannot parse k8s version: {version}")
    return (int(match.group(1)), int(match.group(2)))

def resolve_gke_version(cluster_name, target_minor):
    '''Resolve a real, currently-valid GKE version for target_minor (e.g. "1.35") — unlike EKS,
    GKE never accepts a bare "X.Y.0" (confirmed live 2026-09-16: GCPManagedControlPlane rejects
    it with "No valid versions with the prefix ... found").'''

    gcp_creds = vault_secrets_data['secrets']['gcp']['credentials']
    project_id = gcp_creds['project_id']
    location = gcp_creds.get('region') or gcp_creds.get('zone')

    channel_output, _ = run_command(
        f"gcloud container clusters describe {cluster_name} --zone {location} --project {project_id} "
        f"--format='value(releaseChannel.channel)'",
        allow_errors=True
    )
    channel = channel_output.strip()

    config_output, _ = run_command(
        f"gcloud container get-server-config --zone {location} --project {project_id} --format=json"
    )
    server_config = json.loads(config_output)

    valid_versions = []
    for c in server_config.get("channels", []):
        if c.get("channel") == channel:
            valid_versions = c.get("validVersions", [])
            break
    if not valid_versions:
        valid_versions = server_config.get("validMasterVersions", [])

    patches = sorted(
        {v.split("-gke.")[0] for v in valid_versions if v.startswith(f"{target_minor}.")},
        key=lambda v: int(v.rsplit(".", 1)[1])
    )
    if not patches:
        raise Exception(f"No valid GKE version found for minor {target_minor} (channel '{channel}')")
    return "v" + patches[-1]

def azure_k8s_version(minor):
    '''Exact vX.Y.Z the Azure upgrade patches a minor to'''

    if minor not in AZURE_K8S_VERSION_BY_MINOR:
        raise Exception(f"No Azure k8s version for minor {minor} in AZURE_K8S_VERSION_BY_MINOR")
    return AZURE_K8S_VERSION_BY_MINOR[minor]

def bump_k8s_version(keos_cluster, cluster_name, target_minor, start_from_k8s_version, dry_run, provider=None, node_image_map=None):
    '''AWS: single patch (CAPA steps it internally). Azure/GCP: step one minor at a time —
    Azure via node_image_map; GCP because GKE rejects a >1-minor master jump (confirmed live
    2026-09-16, see Tasks/PLT-4792/Issues/gke-master-upgrade-single-minor-only.md).'''

    current_version = keos_cluster["spec"]["k8s_version"]
    current_minor = parse_k8s_minor(current_version)
    target_minor_tuple = parse_k8s_minor(target_minor)

    if current_minor == target_minor_tuple:
        print(f"[INFO] k8s_version already at target {target_minor}: SKIP")
        if provider == "azure":
            # Resuming after a crash right at the final step: k8s_version already matches
            # target, but the worker rollout it triggered may not have converged yet.
            for wn in keos_cluster["spec"].get("worker_nodes", []):
                if wn.get("node_image"):
                    wait_for_capi_md_convergence(cluster_name, wn["name"], current_version)
        elif provider == "gcp":
            # Same resume case: the control plane is already at target but node pools may not be.
            wait_for_gke_node_pool_convergence(cluster_name, target_minor)
        return False
    if current_minor > target_minor_tuple:
        # Plain Exception, not sys.exit(): SystemExit isn't an Exception subclass and would
        # skip the critical section's controlled-recovery except block (webhooks stay disabled).
        raise Exception(f"Cluster k8s_version ({current_version}) is newer than the requested target (v{target_minor}.0) — downgrade is not supported")

    if provider == "gcp":
        target_version = resolve_gke_version(cluster_name, target_minor)
    elif provider == "azure":
        target_version = azure_k8s_version(target_minor)
    else:
        target_version = f"v{target_minor}.0"
    print(f"[INFO] Planned k8s_version bump: {current_version} -> {target_version}")
    if provider == "azure":
        steps = []
        step_major, step_minor = current_minor
        target_major, target_minor_num = target_minor_tuple
        while (step_major, step_minor) != (target_major, target_minor_num):
            step_minor += 1
            steps.append(azure_k8s_version(f"{step_major}.{step_minor}"))
        print(f"[INFO] Control plane will step through each minor in order: {' -> '.join([current_version] + steps)}")

        # Validated here, ahead of the dry_run cutoff below, so a malformed --node-image-map
        # is caught by a dry-run too, not only once a real bump is confirmed.
        if not node_image_map:
            raise Exception("provider=azure requires --node-image-map for a k8s_version bump")
        try:
            image_map = json.loads(node_image_map) if isinstance(node_image_map, str) else node_image_map
        except Exception as e:
            raise Exception(f"--node-image-map is not valid JSON: {e}")

        # Must mirror isNodeImage in cluster-operator api/v1beta1/keoscluster_webhook.go
        node_image_re = re.compile(
            r'(?:^/subscriptions/[\w-]+/resourceGroups/[\w.-]+/providers/Microsoft\.Compute/images/[\w.-]+\Z)'
            r'|(?:^/CommunityGalleries/[\w.-]+/images/[\w.-]+/versions/[\w.-]+\Z)',
            re.IGNORECASE | re.ASCII,
        )
        bad_images = {k: v for k, v in image_map.items() if not node_image_re.match(str(v))}
        if bad_images:
            raise Exception(
                "--node-image-map values must have the format "
                "/subscriptions/[SUBSCRIPTION_ID]/resourceGroups/[RESOURCE_GROUP]/providers/Microsoft.Compute/images/[IMAGE_NAME] "
                "or /CommunityGalleries/[GALLERY_ID]/Images/[REPO_NAME]/Versions/[IMAGE_VERSION]. "
                "A Compute Gallery (SIG) resource ID is not accepted by the KeosCluster webhook and, because "
                f"this script disables that webhook, it would be persisted and break every later reconcile: {bad_images}"
            )

        # Same reasoning as the format check above: the per-minor completeness check the
        # stepping loop does later (missing an entry for minor X.Y) is pure map lookup against
        # `steps`, already computed — no reason to wait for a real run to catch a short map.
        missing_minors = [s.lstrip("v").rsplit(".", 1)[0] for s in steps if s.lstrip("v").rsplit(".", 1)[0] not in image_map]
        if missing_minors:
            raise Exception(f"--node-image-map is missing an entry for minor(s): {', '.join(missing_minors)}")

    if dry_run:
        print("[INFO] Bumping k8s_version: DRY-RUN")
        return False

    if not start_from_k8s_version:
        while True:
            answer = input(f"Proceed with the k8s_version bump {current_version} -> {target_version}? [y/N]: ").strip().lower()
            if answer in ("", "n", "no"):
                print("[INFO] k8s_version bump: SKIP (not confirmed)")
                return False
            if answer in ("y", "yes"):
                break
            print("[WARN] Please answer 'y' or 'n'")

    if provider == "azure":
        major, minor = current_minor
        target_major, target_minor_num = target_minor_tuple

        # Resuming after an interrupted run: KeosCluster.spec.k8s_version may already say
        # the current step, but that doesn't mean it converged — verify for real before
        # stepping any further.
        wait_for_capi_kcp_version(cluster_name, f"v{major}.{minor}.0")

        cp_global_network_policy("patch", keos_cluster, backup_dir, dry_run)
        capsule_nodes_webhook("patch", backup_dir, dry_run)
        try:
            while (major, minor) != (target_major, target_minor_num):
                minor += 1
                step_version = azure_k8s_version(f"{major}.{minor}")
                step_key = f"{major}.{minor}"
                step_image = image_map.get(step_key)
                if not step_image:
                    raise Exception(f"--node-image-map is missing an entry for minor {step_key}")

                print(f"[INFO] Stepping control plane to {step_version}:", end=" ", flush=True)
                ops = [
                    {"op": "replace", "path": "/spec/k8s_version", "value": step_version},
                    {"op": "replace", "path": "/spec/control_plane/node_image", "value": step_image},
                ]
                # cluster-operator bumps every worker MD's spec.version at EACH step
                # regardless of node_image (see below) — patch node_image here too, every
                # step, so the replaced Machine actually boots the matching kubelet.
                for i, wn in enumerate(keos_cluster["spec"].get("worker_nodes", [])):
                    if wn.get("node_image"):
                        ops.append({"op": "replace", "path": f"/spec/worker_nodes/{i}/node_image", "value": step_image})
                command = (
                    kubectl + " patch keoscluster " + cluster_name + " -n cluster-" + cluster_name +
                    " --type=json -p '" + json.dumps(ops) + "'"
                )
                run_command(command)
                print("OK")
                wait_for_capi_kcp_version(cluster_name, step_version)
                # Wait for the real rollout this step's patch triggered (both k8s_version
                # and node_image now change together, see comment above).
                for wn in keos_cluster["spec"].get("worker_nodes", []):
                    if wn.get("node_image"):
                        wait_for_capi_md_convergence(cluster_name, wn["name"], step_version)
                print(f"[INFO] Letting the cluster settle for {STEP_SETTLE_SECONDS}s before the next step:", end=" ", flush=True)
                time.sleep(STEP_SETTLE_SECONDS)
                print("OK")
        finally:
            cp_global_network_policy("restore", keos_cluster, backup_dir, dry_run)
            capsule_nodes_webhook("restore", backup_dir, dry_run)
        return True

    if provider == "gcp":
        major, minor = current_minor
        target_major, target_minor_num = target_minor_tuple
        steps = []
        while (major, minor) != (target_major, target_minor_num):
            minor += 1
            steps.append(f"{major}.{minor}")
        print(f"[INFO] Control plane will step through each minor in order: {' -> '.join([current_version] + steps)}")
        for step_key in steps:
            step_version = resolve_gke_version(cluster_name, step_key)
            print(f"[INFO] Stepping control plane to {step_version}:", end=" ", flush=True)
            command = (
                kubectl + " patch keoscluster " + cluster_name + " -n cluster-" + cluster_name +
                " --type=merge -p '{\"spec\":{\"k8s_version\":\"" + step_version + "\"}}'"
            )
            run_command(command)
            print("OK")
            wait_for_k8s_version_bump(cluster_name, provider, step_key)
            # GKE only tolerates nodes 2 minors behind the CP, so workers must converge before
            # the next step, not at the end (live 2026-09-18: ended 3 minors behind).
            wait_for_gke_node_pool_convergence(cluster_name, step_key)
            wait_for_keoscluster_settled(cluster_name)
        return True

    print(f"[INFO] Patching k8s_version to {target_version}:", end=" ", flush=True)
    command = (
        kubectl + " patch keoscluster " + cluster_name + " -n cluster-" + cluster_name +
        " --type=merge -p '{\"spec\":{\"k8s_version\":\"" + target_version + "\"}}'"
    )
    run_command(command)
    print("OK")
    return True

def verify_control_plane_patch_propagated(cluster_name, target_minor, timeout_seconds=120, poll_interval=10):
    '''Verify the k8s_version bump reached AWSManagedControlPlane before the long
    AWS-side wait — guards against the PLT-4265 annotation-resync gap.'''

    target_version = f"v{target_minor}.0"
    print(f"[INFO] Verifying cluster-operator propagated the bump to AWSManagedControlPlane (timeout {timeout_seconds}s):", end=" ", flush=True)
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        output, _ = run_command(
            f"{kubectl} -n cluster-{cluster_name} get awsmanagedcontrolplane {cluster_name}-control-plane -o jsonpath='{{.spec.version}}'",
            allow_errors=True
        )
        if output.strip() == target_version:
            print("OK")
            return
        time.sleep(poll_interval)
    raise Exception(
        f"cluster-operator never propagated k8s_version to AWSManagedControlPlane "
        f"(still not {target_version} after {timeout_seconds}s) — keoscluster-controller-manager "
        f"likely reset its diff-tracking annotation (cluster-operator.stratio.com/last-configuration) "
        f"on restart and treated this reconcile as a first-time sync instead of detecting the "
        f"k8s_version change. Check the annotation and keoscluster-controller-manager logs before retrying "
        f"— do not just re-run this script, the patched KeosCluster spec already matches the target "
        f"so a plain re-run would SKIP the bump step entirely."
    )

def wait_for_k8s_version_bump(cluster_name, provider, target_minor, timeout_minutes=None):
    '''Wait for a k8s_version bump to fully land. AWS: status.ready can read True transiently
    between CAPA's internal minor steps (observed live), so poll `aws eks describe-cluster`
    directly instead. Azure reuses bump_k8s_version()'s own convergence check. GCP: same
    transient-ready risk confirmed live 2026-09-16 (status.ready read True while
    GCPManagedControlPlane was stuck in a permanent error loop) — poll `gcloud container
    clusters describe` directly instead of the generic ready wait.'''

    if timeout_minutes is None:
        timeout_minutes = config["control_plane_timeout"]
    if provider == "aws":
        verify_control_plane_patch_propagated(cluster_name, target_minor)
        print(f"[INFO] Waiting for the real EKS control plane to reach {target_minor} (timeout {timeout_minutes}m):", end=" ", flush=True)
        deadline = time.time() + timeout_minutes * 60
        while time.time() < deadline:
            output, _ = run_command(
                f"aws eks describe-cluster --name {cluster_name} --query 'cluster.[status,version]' --output text",
                allow_errors=True
            )
            parts = output.split()
            if len(parts) == 2 and parts[0] == "ACTIVE" and parts[1] == target_minor:
                print("OK")
                return
            time.sleep(30)
        raise Exception(f"Timed out after {timeout_minutes}m waiting for the EKS control plane to reach {target_minor}")

    if provider == "azure":
        wait_for_capi_kcp_version(cluster_name, azure_k8s_version(target_minor), timeout_minutes)
        return

    if provider == "gcp":
        gcp_creds = vault_secrets_data['secrets']['gcp']['credentials']
        project_id = gcp_creds['project_id']
        location = gcp_creds.get('region') or gcp_creds.get('zone')
        print(f"[INFO] Waiting for the real GKE control plane to reach {target_minor} (timeout {timeout_minutes}m):", end=" ", flush=True)
        deadline = time.time() + timeout_minutes * 60
        while time.time() < deadline:
            output, _ = run_command(
                f"gcloud container clusters describe {cluster_name} --zone {location} --project {project_id} "
                f"--format='value(status,currentMasterVersion)'",
                allow_errors=True
            )
            parts = output.split()
            if len(parts) == 2 and parts[0] == "RUNNING" and parts[1].startswith(f"{target_minor}."):
                print("OK")
                return
            time.sleep(30)
        raise Exception(f"Timed out after {timeout_minutes}m waiting for the GKE control plane to reach {target_minor}")

    print(f"[INFO] Waiting for KeosCluster to be ready after k8s_version bump (timeout {timeout_minutes}m):", end=" ", flush=True)
    command = (
        kubectl + " wait --for=jsonpath=\"{.status.ready}\"=true KeosCluster " +
        cluster_name + " -n cluster-" + cluster_name + f" --timeout {timeout_minutes}m"
    )
    run_command(command)
    print("OK")

def restore_keoscluster_webhooks():
    '''Restore the KEOSCluster webhooks'''

    backup_file = backup_dir + "/cluster-operator/keoscluster-webhooks.yaml"
    resources_webhooks = [
        {"kind": "MutatingWebhookConfiguration", "name": "keoscluster-mutating-webhook-configuration", "namespace": "kube-system"},
        {"kind": "ValidatingWebhookConfiguration", "name": "keoscluster-validating-webhook-configuration", "namespace": "kube-system"},
    ]
    try:
        print("[INFO] Restoring KEOSCluster webhooks from backup:", end =" ", flush=True)
        _, err = run_command(f"{kubectl} create -f {backup_file}", allow_errors=True)
        if err and "AlreadyExists" not in err:
            raise Exception(f"Failed to restore webhooks from backup: {err}")

        # "create" succeeding (or no-op'ing on AlreadyExists) isn't proof the webhook is
        # actually there — verify both objects exist before declaring the restore done.
        for resource in resources_webhooks:
            _, check_err = run_command(f"{kubectl} get {resource['kind']} {resource['name']}", allow_errors=True)
            if "NotFound" in check_err or "not found" in check_err.lower():
                raise Exception(f"{resource['kind']}/{resource['name']} missing after restore attempt")

        print("OK")

        print("[INFO] Labeling and annotating webhooks:", end =" ", flush=True)
        update_annotation_label("app.kubernetes.io/managed-by", "Helm", resources_webhooks, "label")
        update_annotation_label("meta.helm.sh/release-name", "cluster-operator", resources_webhooks)
        update_annotation_label("meta.helm.sh/release-namespace", "kube-system", resources_webhooks)
        print("OK")
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error restoring KEOSCluster webhooks from backup: {e}")
        raise e

def wait_for_capi_md_convergence(cluster_name, wn_name, target_version, stall_minutes=None):
    '''Wait for every worker MachineDeployment of wn_name to converge on target_version —
    checks the real kubeletVersion on each Node, not just spec.version (a Machine can say
    the right version while still running the old node_image's kubelet, see PLAN.md).'''

    if stall_minutes is None:
        stall_minutes = config["node_convergence_timeout"]
    cp_namespace = "cluster-" + cluster_name
    target_minor_prefix = "v" + ".".join(target_version.lstrip("v").split(".")[:2])
    print(f"[INFO] Waiting for the real worker nodes ({wn_name}) to reach {target_version} (timeout {stall_minutes}m without progress):", end=" ", flush=True)
    best_progress = -1
    deadline = time.time() + stall_minutes * 60
    last_orphan_check = 0
    while time.time() < deadline:
        # The KCP can converge before an orphaned CP Node is confirmed; it then blocks this rollout.
        if time.time() - last_orphan_check > CP_ORPHAN_CHECK_INTERVAL_SECONDS:
            cleanup_orphaned_cp_resources(cluster_name, config["dry_run"])
            last_orphan_check = time.time()
        progress = best_progress
        output, _ = run_command(
            f"{kubectl} get machinedeployment -n {cp_namespace} -o json",
            allow_errors=True
        )
        nodes_output, _ = run_command(f"{kubectl} get nodes -o json", allow_errors=True)
        try:
            mds = [
                md for md in json.loads(output).get("items", [])
                if md.get("metadata", {}).get("name", "").startswith(f"{wn_name}-md-")
            ]
            spec_converged = bool(mds) and all(
                md.get("spec", {}).get("template", {}).get("spec", {}).get("version") == target_version and
                md.get("status", {}).get("phase") == "Running" and
                md.get("status", {}).get("unavailableReplicas", 0) in (0, None) and
                md.get("status", {}).get("replicas") == md.get("status", {}).get("readyReplicas") == md.get("status", {}).get("updatedReplicas")
                for md in mds
            )
            wn_nodes = [
                node for node in json.loads(nodes_output).get("items", [])
                if node.get("metadata", {}).get("name", "").startswith(f"{wn_name}-md-")
            ]
            progress = sum(
                1 for node in wn_nodes
                if node.get("status", {}).get("nodeInfo", {}).get("kubeletVersion", "").startswith(target_minor_prefix)
            )
            expected_nodes = sum(md.get("status", {}).get("replicas") or 0 for md in mds)
            desired_nodes = sum(md.get("spec", {}).get("replicas") or 0 for md in mds)
            # A group the cluster-autoscaler scaled to 0 has no Node to check; spec_converged covers it.
            kubelet_converged = progress == len(wn_nodes) and (bool(wn_nodes) or desired_nodes == expected_nodes == 0)
            converged = spec_converged and kubelet_converged and len(wn_nodes) == expected_nodes
        except (ValueError, TypeError):
            converged = False
        if converged:
            print("OK")
            return
        if progress > best_progress:
            best_progress = progress
            deadline = time.time() + stall_minutes * 60
        time.sleep(10)
    raise Exception(f"No progress for {stall_minutes}m waiting for worker nodes ({wn_name}) to reach {target_version} ({best_progress} node(s) converged)")

def wait_for_keoscluster_settled(cluster_name, timeout_minutes=30):
    '''Wait for cluster-operator to finish its own reconcile — not the same as the infrastructure
    having converged. Patching the next step mid-reconcile left the control plane stuck once
    (live 2026-09-18, 19s before it closed); Azure buys the same margin with a fixed sleep.'''

    print(f"[INFO] Waiting for the KeosCluster to settle before the next step (timeout {timeout_minutes}m):", end=" ", flush=True)
    deadline = time.time() + timeout_minutes * 60
    while time.time() < deadline:
        output, _ = run_command(
            f"{kubectl} get keoscluster {cluster_name} -n cluster-{cluster_name} "
            f"-o jsonpath='{{.status.ready}} {{.status.phase}}'",
            allow_errors=True
        )
        if output.strip() == "true Provisioned":
            print("OK")
            return
        time.sleep(15)
    raise Exception(f"Timed out after {timeout_minutes}m waiting for the KeosCluster to settle")

def wait_for_gke_node_pool_convergence(cluster_name, target_minor, stall_minutes=None):
    '''GCP only: wait for every GKE node pool AND every real node to reach target_minor. GKE sets a
    pool's `version` to the target as soon as it accepts the request, before any node has rolled
    (live 2026-09-18), so check the real kubeletVersion too — pools with 0 nodes have none.'''

    gcp_creds = vault_secrets_data['secrets']['gcp']['credentials']
    project_id = gcp_creds['project_id']
    location = gcp_creds.get('region') or gcp_creds.get('zone')
    if stall_minutes is None:
        stall_minutes = config["node_convergence_timeout"]
    print(f"[INFO] Waiting for every GKE node pool and node to reach {target_minor} (timeout {stall_minutes}m without progress):", end=" ", flush=True)
    best_progress = -1
    deadline = time.time() + stall_minutes * 60
    while time.time() < deadline:
        progress = best_progress
        pools_output, _ = run_command(
            f"gcloud container node-pools list --cluster {cluster_name} --zone {location} "
            f"--project {project_id} --format='value(name,version,status)'",
            allow_errors=True
        )
        nodes_output, _ = run_command(f"{kubectl} get nodes -o json", allow_errors=True)
        pools = [line.split() for line in pools_output.splitlines() if line.strip()]
        converged_pools = sum(
            1 for p in pools if len(p) == 3 and p[2] == "RUNNING" and p[1].startswith(f"{target_minor}.")
        )
        pools_converged = bool(pools) and converged_pools == len(pools)
        try:
            nodes = json.loads(nodes_output).get("items", [])
            converged_nodes = sum(
                1 for node in nodes
                if node.get("status", {}).get("nodeInfo", {}).get("kubeletVersion", "").startswith(f"v{target_minor}.")
            )
            kubelets_converged = converged_nodes == len(nodes)
            progress = converged_pools + converged_nodes
        except (ValueError, TypeError):
            kubelets_converged = False
        if pools_converged and kubelets_converged:
            print("OK")
            return
        if progress > best_progress:
            best_progress = progress
            deadline = time.time() + stall_minutes * 60
        time.sleep(30)
    raise Exception(f"No progress for {stall_minutes}m waiting for GKE node pools to reach {target_minor} ({best_progress} pool(s) + node(s) converged)")

_orphan_member_first_seen = {}
_orphan_node_first_seen = {}

def confirmed_orphans(candidates, key_of, tracker):
    '''Track a first-seen timestamp per candidate across polls and return those that have held
    the state for CP_ORPHAN_CONFIRM_SECONDS, oldest first. Candidates that recovered are dropped.'''

    now = time.time()
    keys = {key_of(c) for c in candidates}
    for key in keys:
        tracker.setdefault(key, now)
    for stale in set(tracker) - keys:
        del tracker[stale]
    confirmed = [c for c in candidates if now - tracker[key_of(c)] >= CP_ORPHAN_CONFIRM_SECONDS]
    return sorted(confirmed, key=lambda c: tracker[key_of(c)])

def cleanup_orphaned_cp_resources(cluster_name, dry_run):
    '''Azure only: remove a CP etcd member or Node left behind when cluster-api's Machine
    controller silently skips its cleanup on delete (PLT-4792, cluster-api#13221 family +
    machine_controller.go errNilNodeRef). Listing is read-only; removals skip under dry_run.'''

    cp_namespace = "cluster-" + cluster_name

    machine_output, _ = run_command(
        f"{kubectl} get machine -n {cp_namespace} -l cluster.x-k8s.io/control-plane -o json",
        allow_errors=True
    )
    try:
        machines = json.loads(machine_output).get("items", [])
    except (ValueError, TypeError):
        return  # transient kubectl failure — retried on the next interval, not worth aborting the bump over
    if not machines:
        # An empty result means the query itself failed transiently — a real CP always has
        # at least one Machine. Otherwise every live control-plane Node gets flagged as
        # orphaned and deleted (seen live 2026-09-14).
        return

    # Match on Node names like cluster-api's own reconcileEtcdMembers does: an etcd member is
    # named after the Node, which is not guaranteed to equal the Machine name.
    live_node_names = {
        m["status"]["nodeRef"]["name"] for m in machines
        if m.get("status", {}).get("nodeRef")
    }
    if not live_node_names:
        return  # every Machine is still provisioning — nothing can be judged orphaned yet

    node_output, _ = run_command(
        f"{kubectl} get node -l node-role.kubernetes.io/control-plane -o json",
        allow_errors=True
    )
    try:
        nodes = json.loads(node_output).get("items", [])
    except (ValueError, TypeError):
        return
    if not nodes:
        return

    # A mixed 3.5/3.6 etcd can answer members with an empty name (az-5180-a2), so a member is also matched by its peer URL host
    live_addresses = {
        a["address"] for obj in machines + nodes for a in obj.get("status", {}).get("addresses") or []
        if a.get("type") in ("InternalIP", "ExternalIP") and a.get("address")
    }

    running_node = next(
        (m["status"]["nodeRef"]["name"] for m in machines
         if m.get("status", {}).get("phase") == "Running" and m.get("status", {}).get("nodeRef")),
        None
    )
    if running_node:
        etcdctl_tls = (
            "--cacert=/etc/kubernetes/pki/etcd/ca.crt "
            "--cert=/etc/kubernetes/pki/etcd/server.crt "
            "--key=/etc/kubernetes/pki/etcd/server.key "
        )
        etcdctl_exec = f"{kubectl} exec -n kube-system etcd-{running_node} -c etcd -- etcdctl "
        etcdctl = etcdctl_exec + "--endpoints=https://127.0.0.1:2379 " + etcdctl_tls
        member_output, _ = run_command(etcdctl + "member list -w json", allow_errors=True)
        try:
            members = json.loads(member_output).get("members", [])
        except (ValueError, TypeError):
            members = []
        if members:
            def member_is_healthy(member):
                # A running member is not an orphan; one that never started (mid-join leak) has no client URL to answer
                for url in member.get("clientURLs") or []:
                    out, _ = run_command(etcdctl_exec + f"--endpoints={url} " + etcdctl_tls + "endpoint health --command-timeout=5s", allow_errors=True)
                    if " is healthy:" in out:
                        return True
                return False
            orphans = [
                m for m in members
                if m.get("name", "") not in live_node_names
                and not {urlparse(u).hostname for u in m.get("peerURLs") or []} & live_addresses
                and not member_is_healthy(m)
            ]
            # A healthy candidate drops out of the list, so its hold restarts if it turns unhealthy later
            confirmed = confirmed_orphans(orphans, lambda m: m["ID"], _orphan_member_first_seen)
            if orphans and not confirmed:
                print(f"[INFO] {len(orphans)} etcd member(s) with no matching Node — holding until the confirmation window elapses")
            elif confirmed and len(members) < 3:
                print(f"[WARN] Orphaned etcd member(s) confirmed but only {len(members)} member(s) present — refusing to remove")
            elif confirmed:
                member = confirmed[0]
                member_id = member.get("name") or f"{member['ID']:x}"
                print(f"[WARN] Orphaned etcd member with no matching Node: {member_id}")
                if not dry_run:
                    _, err = run_command(etcdctl + f"member remove {member['ID']:x}", allow_errors=True)
                    if err:
                        print(f"[WARN] Failed to remove orphaned etcd member {member_id}: {err.strip()}")
                    else:
                        print(f"[INFO] Removed orphaned etcd member {member_id}")

    # Only Ready=Unknown (kubelet gone) is an orphan: Ready=False or no Ready condition is a CP still joining.
    orphan_nodes = [
        n for n in nodes
        if n["metadata"]["name"] not in live_node_names
        and any(c.get("type") == "Ready" and c.get("status") == "Unknown"
                for c in n.get("status", {}).get("conditions", []))
    ]
    confirmed_nodes = confirmed_orphans(orphan_nodes, lambda n: n["metadata"]["name"], _orphan_node_first_seen)
    if orphan_nodes and not confirmed_nodes:
        print(f"[INFO] {len(orphan_nodes)} control-plane Node(s) with no matching Machine — holding until the confirmation window elapses")
    elif confirmed_nodes and len(nodes) < 2:
        print(f"[WARN] Orphaned Node(s) confirmed but only {len(nodes)} control-plane Node(s) present — refusing to delete")
    elif confirmed_nodes:
        node_name = confirmed_nodes[0]["metadata"]["name"]
        print(f"[WARN] Orphaned Node with no matching Machine: {node_name}")
        if not dry_run:
            _, err = run_command(f"{kubectl} delete node {node_name}", allow_errors=True)
            if err:
                print(f"[WARN] Failed to delete orphaned Node {node_name}: {err.strip()}")
            else:
                print(f"[INFO] Deleted orphaned Node {node_name}")

def wait_for_capi_kcp_version(cluster_name, target_version, timeout_minutes=None):
    '''Wait for the real CP rollout to converge on target_version's minor.'''

    if timeout_minutes is None:
        timeout_minutes = config["control_plane_timeout"]
    kcp_name = cluster_name + "-control-plane"
    cp_namespace = "cluster-" + cluster_name
    target_minor_prefix = "v" + ".".join(target_version.lstrip("v").split(".")[:2]) + "."
    print(f"[INFO] Waiting for the real control plane to reach {target_version} (timeout {timeout_minutes}m):", end=" ", flush=True)
    loop_start = time.time()
    deadline = loop_start + timeout_minutes * 60
    last_orphan_check = loop_start
    while time.time() < deadline:
        output, _ = run_command(
            f"{kubectl} get kubeadmcontrolplane {kcp_name} -n {cp_namespace} -o json",
            allow_errors=True
        )
        try:
            kcp = json.loads(output)
            status = kcp.get("status", {})
            desired_replicas = kcp.get("spec", {}).get("replicas")
            replicas = status.get("replicas")
            ready_replicas = status.get("readyReplicas")
            updated_replicas = status.get("updatedReplicas")
            converged = (
                status.get("version", "").startswith(target_minor_prefix) and
                status.get("ready") is True and
                replicas == ready_replicas == updated_replicas == desired_replicas
            )
        except (ValueError, TypeError):
            converged = False
        if converged:
            print("OK")
            return
        now = time.time()
        if now - loop_start > CP_ORPHAN_CHECK_GRACE_SECONDS and now - last_orphan_check > CP_ORPHAN_CHECK_INTERVAL_SECONDS:
            cleanup_orphaned_cp_resources(cluster_name, config["dry_run"])
            last_orphan_check = now
        time.sleep(10)
    raise Exception(f"Timed out after {timeout_minutes}m waiting for KubeadmControlPlane to converge on {target_version}")

def start_keoscluster_controller():
    '''Start the KEOSCluster controller'''

    try:
        print("[INFO] Starting keoscluster-controller-manager deployment:", end =" ", flush=True)

        run_command(f"{kubectl} scale deployment -n kube-system keoscluster-controller-manager --replicas=2")
        run_command(f"{kubectl} wait --for=condition=Available deployment/keoscluster-controller-manager -n kube-system --timeout=300s")
        print("OK")

    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Error starting the KEOSCluster controller: {e}")

        raise e

def configure_aws_credentials(vault_secrets_data):
    print("[INFO] Configuring AWS CLI credentials", end=" ", flush=True)

    aws_creds = vault_secrets_data['secrets']['aws']['credentials']
    aws_access_key = aws_creds['access_key']
    aws_secret_key = aws_creds['secret_key']
    aws_region = aws_creds['region']
    role_arn = aws_creds.get('role_arn')

    # Disable AWS pager inside containers
    os.environ["AWS_PAGER"] = ""

    # Base credentials
    os.environ["AWS_ACCESS_KEY_ID"] = aws_access_key
    os.environ["AWS_SECRET_ACCESS_KEY"] = aws_secret_key
    os.environ["AWS_DEFAULT_REGION"] = aws_region

    # If role_arn exists → assume role
    if role_arn:
        assume_cmd = [
            "aws", "sts", "assume-role",
            "--role-arn", role_arn,
            "--role-session-name", "upgrade-session"
        ]

        result = subprocess.run(assume_cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print("FAILED")
            print(result.stderr)
            sys.exit(1)

        creds = json.loads(result.stdout)["Credentials"]

        os.environ["AWS_ACCESS_KEY_ID"] = creds["AccessKeyId"]
        os.environ["AWS_SECRET_ACCESS_KEY"] = creds["SecretAccessKey"]
        os.environ["AWS_SESSION_TOKEN"] = creds["SessionToken"]

    print("OK")

def configure_azure_credentials(vault_secrets_data):
    print("[INFO] Configuring Azure CLI credentials", end=" ", flush=True)
    azure_client_id = vault_secrets_data['secrets']['azure']['credentials']['client_id']
    azure_client_secret = vault_secrets_data['secrets']['azure']['credentials']['client_secret']
    azure_subscription_id = vault_secrets_data['secrets']['azure']['credentials']['subscription_id']
    azure_tenant_id = vault_secrets_data['secrets']['azure']['credentials']['tenant_id']

    command = f"az login --service-principal --username {azure_client_id} \
                --password {azure_client_secret} --tenant {azure_tenant_id}"

    try:
        run_command(command)
        print("OK")
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] Azure CLI login failed: {e}")
        sys.exit(1)

def configure_gcp_credentials(vault_secrets_data):
    """Configure GCP gcloud credentials from service account key"""
    print("[INFO] Configuring GCP gcloud credentials", end=" ", flush=True)

    try:
        gcp_creds = vault_secrets_data['secrets']['gcp']['credentials']
        project_id = gcp_creds['project_id']

        # Service account key: either the JSON content (service_account_key) or the
        # loose fields keos-installer writes to secrets.yml (client_email, private_key, ...)
        key_data = gcp_creds.get('service_account_key')
        if not key_data and 'client_email' in gcp_creds and 'private_key' in gcp_creds:
            key_data = {
                "type": "service_account",
                "project_id": project_id,
                "private_key_id": gcp_creds.get('private_key_id', ''),
                "private_key": gcp_creds['private_key'],
                "client_email": gcp_creds['client_email'],
                "client_id": gcp_creds.get('client_id', ''),
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        if not key_data:
            print("FAILED")
            print("[ERROR] secrets.gcp.credentials has neither service_account_key nor client_email/private_key")
            sys.exit(1)

        # Write service account key to temporary file
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as key_file:
            json.dump(key_data, key_file)
            key_path = key_file.name

        # Activate service account
        activate_cmd = f"gcloud auth activate-service-account --key-file={key_path} --quiet"
        result = subprocess.run(activate_cmd, shell=True, capture_output=True, text=True)

        # Clean up key file
        os.remove(key_path)

        if result.returncode != 0:
            print("FAILED")
            print(f"[ERROR] gcloud auth failed: {result.stderr}")
            sys.exit(1)

        # The active account must be the one from secrets.yml, not the VM default one
        expected_account = key_data.get('client_email')
        active_account = subprocess.run("gcloud config get-value account", shell=True,
                                        capture_output=True, text=True).stdout.strip()
        if expected_account and active_account != expected_account:
            print("FAILED")
            print(f"[ERROR] Active gcloud account is {active_account or 'none'}, expected {expected_account}")
            sys.exit(1)

        # Set default project
        project_cmd = f"gcloud config set project {project_id} --quiet"
        result = subprocess.run(project_cmd, shell=True, capture_output=True, text=True)

        if result.returncode != 0:
            print("FAILED")
            print(f"[ERROR] Setting GCP project failed: {result.stderr}")
            sys.exit(1)

        print("OK")

    except KeyError as e:
        print("FAILED")
        print(f"[ERROR] Missing GCP credential field: {e}")
        sys.exit(1)
    except Exception as e:
        print("FAILED")
        print(f"[ERROR] GCP credential configuration failed: {e}")
        sys.exit(1)

def activate_capg_service_account(kubectl, kubeconfig):
    """
    Activates the CAPG service account from capg-manager-bootstrap-credentials
    and regenerates kubeconfig so gke-gcloud-auth-plugin uses this identity.
    """

    print("[INFO] Activating CAPG service account:", end=" ", flush=True)

    try:
        # Get credentials.json from secret
        cmd = (
            f"{kubectl} -n capg-system get secret "
            f"capg-manager-bootstrap-credentials "
            f"-o jsonpath='{{.data.credentials\\.json}}'"
        )

        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

        if result.returncode != 0 or not result.stdout.strip():
            print("FAILED")
            print(result.stderr)
            sys.exit(1)

        credentials_json = base64.b64decode(result.stdout.strip()).decode("utf-8")
        credentials = json.loads(credentials_json)

        # Write temporary key file
        import tempfile
        key_file = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
        key_file.write(credentials_json)
        key_file.close()
        key_path = key_file.name

        # Activate SA
        subprocess.run(
            f"gcloud auth activate-service-account "
            f"--key-file={key_path} --quiet",
            shell=True,
            check=True
        )

        # Set project
        subprocess.run(
            f"gcloud config set project {credentials['project_id']} --quiet",
            shell=True,
            check=True
        )

        # Extract cluster name from kubeconfig context
        context = subprocess.check_output(
            f"kubectl --kubeconfig {kubeconfig} config current-context",
            shell=True,
            text=True
        ).strip()

        cluster_name = context.split("_")[-1]

        # 🔥 Get region from VAULT secrets (NOT from CAPG secret)
        gcp_creds = vault_secrets_data['secrets']['gcp']['credentials']
        location = gcp_creds.get('region') or gcp_creds.get('zone')

        if not location:
            raise Exception("GCP region/zone not found in vault secrets")

        # Refresh kubeconfig using correct region
        subprocess.run(
            f"KUBECONFIG={kubeconfig} "
            f"gcloud container clusters get-credentials {cluster_name} "
            f"--region {location} "
            f"--project {credentials['project_id']}",
            shell=True,
            check=True
        )

        print("OK")

    except Exception as e:
        print("FAILED")
        print(e)
        sys.exit(1)

if __name__ == '__main__':
    # Set start time
    start_time = time.time()
    print("[INFO] Starting cluster upgrade process")
    print("[INFO] Setting up the environment...")

    # Set backup directory
    backup_dir = "./backup/upgrade/"
    print("[INFO] Backup directory: " + backup_dir)

    # Configure the logger
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    logger = logging.getLogger(__name__)

    # Parse arguments
    config = parse_args()

    print("[INFO] Mode: " + ("DRY-RUN (no changes will be applied)" if config["dry_run"] else "REAL — applying changes"))

    # Set kubeconfig
    print("[INFO] Setting kubeconfig:", end =" ", flush=True)
    if os.environ.get("KUBECONFIG"):
        kubeconfig = os.environ.get("KUBECONFIG")
    else:
        kubeconfig = os.path.expanduser(config["kubeconfig"])
    print("OK")

    # Check clusterctl version
    print("[INFO] Checking clusterctl version:", end =" ", flush=True)
    command = "clusterctl version -o short"
    status, output = subprocess.getstatusoutput(command)
    if (status != 0) or (get_version(output) < get_version(CLUSTERCTL)):
        print("[ERROR] clusterctl version " + CLUSTERCTL + " is required")
        sys.exit(1)
    print("OK")

    # Check if secrets file and kubeconfig file exist
    print("[INFO] Checking secrets file and kubeconfig file:", end =" ", flush=True)
    if not os.path.exists(config["secrets"]):
        print("[ERROR] Secrets file not found")
        sys.exit(1)
    if not os.path.exists(kubeconfig):
        print("[ERROR] Kubeconfig file not found")
        sys.exit(1)
    print("OK")

    # Get data from vault secrets file (secrets.yml)
    print("[INFO] Reading secrets file", end =" ", flush=True)
    try:
        vault = Vault(config["vault_password"])
        vault_secrets_data = vault.load(open(config["secrets"]).read())
    except Exception as e:
        print("[ERROR] Decoding secrets file failed:\n" + str(e))
        sys.exit(1)
    print("OK")

    # Configure cloud provider CLI
    if 'aws' in vault_secrets_data['secrets']:
        configure_aws_credentials(vault_secrets_data)
    elif 'azure' in vault_secrets_data['secrets']:
        configure_azure_credentials(vault_secrets_data)
    elif 'gcp' in vault_secrets_data['secrets']:
        configure_gcp_credentials(vault_secrets_data)
    else:
        print("[ERROR] Unable to detect provider from secrets file for CLI configuration")
        sys.exit(1)

    # Print kubeconfig path
    print("[INFO] Using kubeconfig: " + kubeconfig)

    # Set kubectl
    print("[INFO] Setting kubectl with kubeconfig", end =" ", flush=True)
    kubectl = "kubectl --kubeconfig " + kubeconfig
    print("OK")

    # Set helm
    print("[INFO] Setting helm with kubeconfig", end =" ", flush=True)
    helm = "helm --kubeconfig " + kubeconfig
    print("OK")

    # Detect provider early from secrets file
    if 'aws' in vault_secrets_data['secrets']:
        provider = "aws"
    elif 'azure' in vault_secrets_data['secrets']:
        provider = "azure"
    elif 'gcp' in vault_secrets_data['secrets']:
        provider = "gcp"
    else:
        print("[ERROR] Unable to detect provider from secrets file")
        sys.exit(1)

    print("[INFO] Detected provider: " + provider)

    # Extract cluster name from kubeconfig context
    try:
        context_cmd = f"kubectl --kubeconfig {kubeconfig} config current-context"
        current_context = subprocess.check_output(context_cmd, shell=True, text=True, stderr=subprocess.DEVNULL).strip()
        # Extract cluster name from context — format varies by provider (EKS/AKS: contains it
        # directly; GKE: gke_project_zone_clustername).
        if provider == "gcp" and "gke_" in current_context:
            cluster_name_guess = current_context.split("_")[-1]
        elif provider == "aws" and "@" in current_context:
            cluster_name_guess = current_context.split("@")[1].split(".")[0]
        else:
            cluster_name_guess = current_context.split("/")[-1].split("@")[-1]
        print(f"[INFO] Detected cluster name from context: {cluster_name_guess}")
    except Exception as e:
        cluster_name_guess = None
        print(f"[WARN] Could not extract cluster name from kubeconfig context: {e}")

    # Validate kubectl access BEFORE trying to get resources
    print("[INFO] Validating kubectl access to the cluster:", end =" ", flush=True)

    def test_kubectl():
        command = kubectl + " get ns >/dev/null 2>&1"
        return subprocess.call(command, shell=True) == 0

    # If kubectl access fails, attempt kubeconfig refresh for supported providers before exiting with error.
    # EKS: a static token (e.g. the create cluster kubeconfig) is refreshed too, since it can expire during the run.
    kubectl_ok = test_kubectl()
    static_token = False
    if provider == "aws" and kubectl_ok:
        view = subprocess.run(f"kubectl --kubeconfig {kubeconfig} config view --minify --raw -o json",
                              shell=True, capture_output=True, text=True)
        users = json.loads(view.stdout).get("users") if view.returncode == 0 and view.stdout.strip() else None
        user = (users[0].get("user") or {}) if users else {}
        static_token = "token" in user and "exec" not in user
    if not kubectl_ok or static_token:
        print("OK (static token, refreshing kubeconfig)" if kubectl_ok else "FAILED (attempting kubeconfig refresh)", flush=True)

        if provider == "aws":
            region = vault_secrets_data['secrets']['aws']['credentials']['region']
            # kubectl already works: if the refresh cannot replace the kubeconfig, put it back and go on
            kubeconfig_backup = open(kubeconfig).read() if kubectl_ok else None
            refresh_error = None

            # Try to get cluster name from context or use provided name
            if cluster_name_guess:
                cluster_name_for_refresh = cluster_name_guess
            elif kubectl_ok:
                refresh_error = "cluster name not detected from context"
            else:
                print("[ERROR] Cannot refresh kubeconfig: cluster name not detected from context")
                print("[HINT] Ensure your kubeconfig has a valid context set")
                sys.exit(1)

            if not refresh_error:
                refresh_cmd = (
                    f"aws eks update-kubeconfig "
                    f"--name {cluster_name_for_refresh} "
                    f"--region {region} "
                    f"--kubeconfig {kubeconfig}"
                )

                print(f"[INFO] Attempting to refresh kubeconfig for cluster: {cluster_name_for_refresh}")
                status = subprocess.call(refresh_cmd, shell=True)

                if status != 0:
                    if not kubectl_ok:
                        print("[ERROR] Failed to refresh kubeconfig")
                        sys.exit(1)
                    refresh_error = "aws eks update-kubeconfig failed"
                else:
                    # Rebuild kubectl with refreshed kubeconfig
                    kubectl = "kubectl --kubeconfig " + kubeconfig

                    if test_kubectl():
                        print("OK (kubeconfig refreshed)")
                    elif not kubectl_ok:
                        print("[ERROR] kubectl still failing after kubeconfig refresh")
                        sys.exit(1)
                    else:
                        refresh_error = "kubectl fails with the refreshed kubeconfig"

            if refresh_error:
                with open(kubeconfig, "w") as f:
                    f.write(kubeconfig_backup)
                print(f"[WARN] Kubeconfig refresh not applied ({refresh_error}): going on with the current kubeconfig. "
                      f"If it carries a static token, the token can expire during the run (Unauthorized); refresh it and relaunch: "
                      f"aws eks update-kubeconfig --name {cluster_name_guess or '<cluster>'} --region {region} --kubeconfig {kubeconfig}")

        elif provider == "azure":
            print("[ERROR] kubectl access failed")
            print("[HINT] For Azure, refresh upgrade credentials:")
            print("[HINT] For Azure, refresh credentials by updating the kubeconfig file:")
            print(f"  1. Locate your kubeconfig at: {kubeconfig}")
            print(f"  2. Update the authentication credentials manually in the file")
            print(f"  3. Ensure the user credentials or service principal tokens are valid")
            print("[ACTION REQUIRED] After updating the credentials in the kubeconfig file, please re-run this script")
            sys.exit(1)

        elif provider == "gcp":
            # Get GCP credentials from vault
            gcp_creds = vault_secrets_data['secrets']['gcp']['credentials']
            project_id = gcp_creds['project_id']
            region = gcp_creds.get('region', gcp_creds.get('zone'))  # Support both region and zone

            # Try to get cluster name from context or use provided name
            if cluster_name_guess:
                cluster_name_for_refresh = cluster_name_guess
            else:
                print("[ERROR] Cannot refresh kubeconfig: cluster name not detected from context")
                print("[HINT] Ensure your kubeconfig has a valid context set")
                sys.exit(1)

            # Determine if it's a regional or zonal cluster
            if region:
                location_flag = f"--region {region}"
            else:
                print("[ERROR] Cannot refresh kubeconfig: region/zone not found in secrets")
                print("[HINT] Ensure 'region' or 'zone' is set in GCP credentials")
                sys.exit(1)

            refresh_cmd = (
                f"KUBECONFIG={kubeconfig} gcloud container clusters get-credentials {cluster_name_for_refresh} "
                f"{location_flag} "
                f"--project {project_id}"
            )

            print(f"[INFO] Attempting to refresh kubeconfig for cluster: {cluster_name_for_refresh}")
            status = subprocess.call(refresh_cmd, shell=True)

            if status != 0:
                print("[ERROR] Failed to refresh kubeconfig")
                sys.exit(1)

            # Rebuild kubectl with refreshed kubeconfig
            kubectl = "kubectl --kubeconfig " + kubeconfig

            if not test_kubectl():
                print("[ERROR] kubectl still failing after kubeconfig refresh")
                sys.exit(1)

            print("OK (kubeconfig refreshed)")

        else:
            print("[ERROR] kubectl access failed and auto-refresh not supported for this provider")
            sys.exit(1)
    else:
        print("OK (no static token, kubeconfig kept)" if provider == "aws" else "OK")

    # Activate CAPG service account and refresh GKE kubeconfig after kubectl validation
    if provider == "gcp":
        activate_capg_service_account(kubectl, kubeconfig)

    # Get KeosCluster and ClusterConfig
    print("[INFO] Getting KeosCluster and ClusterConfig", end =" ", flush=True)
    keos_cluster, cluster_config = get_keos_cluster_cluster_config()
    print("OK")

    # Get cluster_name from KeosCluster metadata
    print("[INFO] Getting cluster name from KeosCluster metadata", end =" ", flush=True)
    if "metadata" in keos_cluster:
        cluster_name = keos_cluster["metadata"]["name"]
    else:
        print("[ERROR] KeosCluster definition not found. Ensure that KeosCluster is defined before ClusterConfig in the descriptor file")
        sys.exit(1)
    print("OK")

    print("[INFO] Cluster name: " + cluster_name)

    # Verify provider matches
    provider_from_cluster = keos_cluster["spec"]["infra_provider"]
    if provider != provider_from_cluster:
        print(f"[WARN] Provider mismatch: detected '{provider}' from secrets but cluster reports '{provider_from_cluster}'")
        provider = provider_from_cluster

    print("[INFO] Provider: " + provider)

    # GKE with logging on: event-exporter crash-loops while the IMDS deny policy blocks it; allow it before the
    # pod health check so a cluster already in that state does not abort here.
    if provider == "gcp" and ensure_imds_allow(GCP_IMDS_ALLOW_GNP, GCP_IMDS_DENY_GNP, GCP_IMDS_ALLOW_EVENT_EXPORTER_SELECTOR, "event-exporter", config["dry_run"]):
        run_command(f"{kubectl} -n kube-system delete pod -l k8s-app=event-exporter --ignore-not-found", allow_errors=True)

    preflight_cluster_health_checks(keos_cluster, cluster_name, provider)

    if not config["dry_run"] and not config["yes"]:
        request_confirmation()

    # Check supported upgrades (provider already retrieved above)
    managed = keos_cluster["spec"]["control_plane"]["managed"]
    if not ((provider == "aws" and managed) or (provider == "azure" and not managed) or (provider == "gcp" and managed)):
        print("[ERROR] Upgrade is only supported for EKS, GKE and Azure VMs clusters")
        sys.exit(1)

    # EKS with cluster-autoscaler: a second one with cloudProvider aws for the MachinePools (installed at the end with 0 replicas).
    # Its IAM and IMDS prerequisites go first, before any change, so a missing permission stops the run here.
    eks_cluster_autoscaler_aws = provider == "aws" and bool(filter_installed_charts({"cluster-autoscaler": common_charts["cluster-autoscaler"]}))
    if eks_cluster_autoscaler_aws:
        ensure_cluster_autoscaler_aws_iam(config["dry_run"])
        ensure_imds_allow_cluster_autoscaler_aws(config["dry_run"])

    # Setting clusterctl env vars
    env_vars = "CLUSTER_TOPOLOGY=true CLUSTERCTL_DISABLE_VERSIONCHECK=true GOPROXY=off"

    # Get and update the helm repository if needed
    helm_repository_current = get_helm_repository(keos_cluster)
    helm_repository = input(f"The current helm repository is: {helm_repository_current}. Do you want to indicate a new helm repository? Press enter or specify new repository: ")
    if helm_repository == "" or helm_repository == helm_repository_current:
        print("[INFO] Helm repository unchanged: SKIP")
    else:
        validate_helm_repository(helm_repository)
        update_helm_repository(cluster_name, helm_repository, config["dry_run"])
        config["helm_repository_override"] = helm_repository

    # Scale down cluster-autoscaler to avoid issues during the upgrade process
    # A relaunch after an aborted run finds it at 0: restore the chart's replicaCount (2) then
    cluster_autoscaler_replicas = scale_cluster_autoscaler(0, config["dry_run"]) or 2

    if provider == "aws":
        ensure_aws_node_annotate_pod_ip_rbac(config["dry_run"])
        ensure_cluster_autoscaler_eks_rbac(cluster_name, config["dry_run"])

    # Configure provider-specific environment variables and credentials for clusterctl
    print("[INFO] Configuring provider-specific environment variables for clusterctl:", end=" ", flush=True)

    if provider == "aws":
        # AWS/CAPA (Cluster API Provider AWS) configuration
        namespace = "capa-system"
        version = CAPA
        # Extract AWS credentials from Kubernetes secret
        credentials = subprocess.getoutput(kubectl + " -n " + namespace + " get secret capa-manager-bootstrap-credentials -o jsonpath='{.data.credentials}'")
        # Enable EKS IAM integration and set base64-encoded credentials
        env_vars += " CAPA_EKS_IAM=true AWS_B64ENCODED_CREDENTIALS=" + credentials
        # MachinePool + EKSAllowAddRoles feature gates for CAPA (needed for AWSManagedMachinePool)
        if managed:
            # clusterctl skips reinstalling CAPA if its version is unchanged, so these
            # env vars are a no-op in that case — report which case this run is in.
            capa_args, _ = run_command(
                f"{kubectl} get deployment capa-controller-manager -n capa-system "
                "-o jsonpath='{.spec.template.spec.containers[?(@.name==\"manager\")].args}'",
                allow_errors=True
            )
            gates_already_active = "MachinePool=true" in capa_args and "EKSAllowAddRoles=true" in capa_args
            if gates_already_active:
                print("[INFO] CAPA feature gates (MachinePool, EKSAllowAddRoles) already active: SKIP")
            else:
                print("[INFO] CAPA feature gates (MachinePool, EKSAllowAddRoles) will be requested for this upgrade "
                      "(only takes effect if clusterctl actually reinstalls CAPA, i.e. its version changes)")
            env_vars += " EXP_MACHINE_POOL=true CAPA_EKS_ADD_ROLES=true"

    elif provider == "gcp":
        # GCP/CAPG (Cluster API Provider GCP) configuration
        namespace = "capg-system"
        version = CAPG
        # Extract GCP service account credentials from Kubernetes secret
        credentials = subprocess.getoutput(kubectl + " -n " + namespace + " get secret capg-manager-bootstrap-credentials -o json | jq -r '.data[\"credentials.json\"]'")
        # Enable experimental features for managed GKE clusters
        if managed:
            env_vars += " EXP_MACHINE_POOL=true EXP_CAPG_GKE=true"
        # Set base64-encoded GCP credentials
        env_vars += " GCP_B64ENCODED_CREDENTIALS=" + credentials

    elif provider == "azure":
        # Azure/CAPZ (Cluster API Provider Azure) configuration
        namespace = "capz-system"
        version = CAPZ
        # Enable experimental machine pool support for managed clusters
        if managed:
            env_vars += " EXP_MACHINE_POOL=true"

        # Configure Azure service principal credentials from vault secrets
        if "credentials" in vault_secrets_data["secrets"]["azure"]:
            credentials = vault_secrets_data["secrets"]["azure"]["credentials"]
            # Encode Azure credentials in base64 format for clusterctl
            env_vars += " AZURE_CLIENT_ID_B64=" + base64.b64encode(credentials["client_id"].encode("ascii")).decode("ascii")
            env_vars += " AZURE_CLIENT_SECRET_B64=" + base64.b64encode(credentials["client_secret"].encode("ascii")).decode("ascii")
            env_vars += " AZURE_SUBSCRIPTION_ID_B64=" + base64.b64encode(credentials["subscription_id"].encode("ascii")).decode("ascii")
            env_vars += " AZURE_TENANT_ID_B64=" + base64.b64encode(credentials["tenant_id"].encode("ascii")).decode("ascii")
        else:
            print("[ERROR] Azure credentials not found in secrets file")
            sys.exit(1)

    print("OK")

    # Set GITHUB_TOKEN env var if exists in vault secrets to avoid hitting github API rate limits during the upgrade process
    print("[INFO] Setting GITHUB_TOKEN environment:", end=" ", flush=True)
    if "github_token" in vault_secrets_data["secrets"]:
        env_vars += " GITHUB_TOKEN=" + vault_secrets_data["secrets"]["github_token"]
        helm = "GITHUB_TOKEN=" + vault_secrets_data["secrets"]["github_token"] + " " + helm
        kubectl = "GITHUB_TOKEN=" + vault_secrets_data["secrets"]["github_token"] + " " + kubectl
        print("OK")
    else:
        print("SKIP (not configured)")

    # Configure backup if not disabled
    if not config["disable_backup"]:
        now = datetime.now()
        backup_dir = backup_dir + now.strftime("%Y%m%d-%H%M%S")
        backup(backup_dir, namespace, cluster_name, config["dry_run"])
    else:
        print("[INFO] Backup disabled: SKIP")

    # Prepare capsule
    if not config["disable_prepare_capsule"]:
        prepare_capsule(config["dry_run"])
    else:
        print("[INFO] Capsule preparation disabled: SKIP")

    # Re-fetch KeosCluster and ClusterConfig to ensure we work with the latest state before upgrading
    print("[INFO] Re-fetching KeosCluster and ClusterConfig:", end=" ", flush=True)
    keos_cluster, cluster_config = get_keos_cluster_cluster_config()
    print("OK")

    private_registry = is_private_registry_enabled(cluster_config)
    private_helm_repo = is_private_helm_repo_enabled(cluster_config)
    cluster_operator_version = config["cluster_operator"]

    charts_to_upgrade = dict(common_charts)
    if provider == "aws":
        # Since aws-load-balancer-controller is optional we need to check if is installed
        aws_eks_charts_installed = filter_installed_charts(aws_eks_charts)
        charts_to_upgrade.update(aws_eks_charts_installed)
    elif provider == "azure":
        charts_to_upgrade.update(azure_vm_charts)
    charts_to_upgrade["cluster-operator"]["version"] = cluster_operator_version

    # Filter out charts that are not installed to avoid errors
    charts_to_upgrade = filter_installed_charts(charts_to_upgrade)

    chart_current_versions, provider_current_versions = print_planned_changes(charts_to_upgrade, provider)

    upgrade_charts(charts_to_upgrade, chart_current_versions)
    print("[INFO] All charts updated successfully")

    # The cluster-autoscaler chart upgrade brings it back to its replicaCount: keep it at 0 until the end
    print("[INFO] Scaling cluster-autoscaler back to 0 after the charts update")
    scale_cluster_autoscaler(0, config["dry_run"])

    # Restore capsule
    if not config["disable_prepare_capsule"]:
        restore_capsule(config["dry_run"])

    # A run killed mid critical-section can leave spec.suspend=true behind, which Flux
    # never reconciles — the wait below would then loop until timeout on every re-run
    # (kubectl requires observedGeneration>=generation, wait/condition.go:73-74).
    suspend_check, _ = run_command(
        f"{kubectl} get helmrelease cluster-operator -n kube-system -o jsonpath='{{.spec.suspend}}'",
        allow_errors=True
    )
    co_leftover_suspend = suspend_check.strip() == "true"
    if co_leftover_suspend:
        print("[WARN] cluster-operator helmrelease is suspended (leftover from a previously interrupted run) — unsuspending before waiting:", end=" ", flush=True)
        run_command(f"{kubectl} patch helmrelease cluster-operator -n kube-system --type merge --patch '{{\"spec\":{{\"suspend\":false}}}}'")
        print("OK")

    print("[INFO] Waiting for the cluster-operator helmrelease to be ready:", end=" ", flush=True)
    cluster_operator_wait_timeout = DRY_RUN_CLUSTER_OPERATOR_WAIT_TIMEOUT if config["dry_run"] else "5m"
    command = f"{kubectl} wait helmrelease cluster-operator -n kube-system --for=condition=Ready --timeout={cluster_operator_wait_timeout}"
    if config["dry_run"] and co_leftover_suspend:
        # --dry-run cannot resume the leftover suspend above, and a suspended HelmRelease never gets Ready
        print("SKIP (left suspended by an interrupted run: the real run resumes it)")
    else:
        try:
            run_command(command)
            print("OK")
        except Exception as e:
            print("[WARN] HelmRelease not ready, checking status...")
            status_cmd = f"{kubectl} get helmrelease cluster-operator -n kube-system -o jsonpath='{{.status}}'"
            status_output, _ = run_command(status_cmd, allow_errors=True)
            print(f"[INFO] HelmRelease status: {status_output}")
            raise e
    print("[INFO] Upgrading Cluster Operator components...")

    # Recovery (except block below) must cover every step from here on — a failure in
    # any of them (e.g. 2026-08-24: the ready/Provisioned check) must not leave the
    # HelmRelease suspended or webhooks/controller in a half-touched state.
    try:
        print("[INFO] Suspending cluster-operator helmrelease:", end =" ", flush=True)
        command = kubectl + " patch helmrelease cluster-operator -n kube-system --type merge --patch '{\"spec\":{\"suspend\":true}}'"
        run_command(command)
        print("OK")

        print("[INFO] Verifying KeosCluster is ready/Provisioned before this critical section:", end=" ", flush=True)
        # Raised to 5min (seen live 2026-08-26: 95s to replace) — real read of current state even in --dry-run, just a short budget since nothing here mutates.
        deadline = time.time() + (DRY_RUN_KEOSCLUSTER_READY_TIMEOUT_SECONDS if config["dry_run"] else 300)
        while True:
            ready_output, _ = run_command(
                f"{kubectl} get keoscluster {cluster_name} -n cluster-{cluster_name} -o jsonpath='{{.status.ready}} {{.status.phase}}'",
                allow_errors=True
            )
            ready_parts = ready_output.split()
            if len(ready_parts) == 2 and ready_parts[0] == "true" and ready_parts[1] == "Provisioned":
                break
            if time.time() >= deadline:
                print("FAILED")
                raise Exception(
                    f"KeosCluster is not ready/Provisioned before this critical section "
                    f"(status: '{ready_output}') — refusing to proceed on top of an unsettled cluster. "
                    f"Investigate and re-run once status.ready=true and status.phase=Provisioned."
                )
            time.sleep(5)
        print("OK")

        stop_keoscluster_controller()

        disable_keoscluster_webhooks()
        update_clusterconfig(cluster_config, charts_to_upgrade, provider, cluster_operator_version)

        # -------------------------------------------------
        # Private registry configuration for GCP (critical: must run before clusterctl upgrade)
        # -------------------------------------------------
        expected_provider_repositories = None
        if private_registry:
            registry_url = get_keos_registry_url(keos_cluster)
            if not registry_url:
                raise Exception("Private registry mode needs a docker_registries entry with keos_registry: true in the KeosCluster")
            print(f"[DEBUG] Using private registry: {registry_url}")
            create_clusterctl_config_for_private_registry(registry_url, provider, pull_through=is_ecr_pull_through_enabled(keos_cluster))
            expected_provider_repositories = private_provider_repositories(registry_url, provider, is_ecr_pull_through_enabled(keos_cluster))
            if provider == "gcp":
                # Also patch GCP CRDs to remove conversion webhooks (caBundle issue)
                config_dir = os.path.expanduser("~/.cluster-api")
                patch_gcp_crd_conversion_webhook(config_dir)

        # -------------------------------------------------
        # GCP CRD conversion webhook cleanup (prevents caBundle PEM error during clusterctl upgrade)
        # -------------------------------------------------
        if provider == "gcp":
            patch_capg_crds_live()
        # -------------------------------------------------
        # Execute clusterctl upgrade
        # -------------------------------------------------
        upgrade_cluster_api_providers(provider, provider_current_versions, expected_provider_repositories)
        print("[INFO] Cluster API providers upgraded successfully")
        restore_capi_capx_ha_replicas(provider)

        # Azure/GCP step the CP one minor at a time and need the controller running to
        # propagate each step (confirmed live 2026-09-16 for GCP: controlPlaneVersion never
        # advanced with the controller stopped). AWS keeps it stopped for its single patch.
        if provider in ("azure", "gcp"):
            start_keoscluster_controller()

        # k8s_version bump — controller stays stopped until the end for AWS only; Azure/GCP
        # step the CP one minor at a time instead (2026-08-24: a direct jump stuck old-etcd CP
        # replicas on Azure).
        k8s_version_bumped = bump_k8s_version(keos_cluster, cluster_name, config["k8s_version"], config["start_from_k8s_version"], config["dry_run"], provider=provider, node_image_map=config["node_image_map"])
    except Exception as e:
        print(f"[ERROR] Critical section failed ({e}) — attempting controlled recovery: restoring webhooks and controller before aborting")
        try:
            restore_keoscluster_webhooks()
            start_keoscluster_controller()
            run_command(
                kubectl + " patch helmrelease cluster-operator -n kube-system --type merge --patch '{\"spec\":{\"suspend\":false}}'",
                allow_errors=True
            )
            print("[INFO] Recovery completed: KeosCluster webhooks and controller restored, but the upgrade itself did NOT complete")
        except Exception as recovery_error:
            print(f"[ERROR] Recovery ALSO failed: {recovery_error}")
            print("[ERROR] Cluster may be left with KeosCluster webhooks disabled and the controller stopped — manual intervention required")
        raise e

    restore_keoscluster_webhooks()
    start_keoscluster_controller()
    print("[INFO] Resuming cluster-operator helmrelease:", end =" ", flush=True)
    command = kubectl + " patch helmrelease cluster-operator -n kube-system --type merge --patch '{\"spec\":{\"suspend\":false}}'"
    run_command(command)
    print("OK")

    print("[INFO] Waiting for the cluster-operator helmrelease to be ready:", end =" ", flush=True)
    cluster_operator_wait_timeout = DRY_RUN_CLUSTER_OPERATOR_WAIT_TIMEOUT if config["dry_run"] else "5m"
    command = kubectl + f" wait helmrelease cluster-operator -n kube-system --for=condition=Ready --timeout={cluster_operator_wait_timeout}"
    if config["dry_run"] and co_leftover_suspend:
        # --dry-run skipped the resume above, so the leftover suspend is still there
        print("SKIP (left suspended by an interrupted run: the real run resumes it)")
    else:
        try:
            run_command(command)
            print("OK")
        except Exception as e:
            print("FAILED")
            print("[ERROR] HelmRelease failed to become ready, checking status...")
            status_cmd = f"{kubectl} get helmrelease cluster-operator -n kube-system -o yaml"
            status_output, _ = run_command(status_cmd, allow_errors=True)
            print(f"[DEBUG] HelmRelease details:\n{status_output}")
            print("[HINT] Check if the Helm chart exists in the registry and credentials are correct")
            raise e

    if k8s_version_bumped:
        # A k8s_version bump can take much longer than the generic 5m wait below —
        # CAPA advances the real control plane one minor at a time (see
        # wait_for_k8s_version_bump() docstring), so wait on the real signal instead.
        wait_for_k8s_version_bump(cluster_name, provider, config["k8s_version"])
    else:
        print("[INFO] Waiting for keoscluster to be ready:", end =" ", flush=True)

        command = (
            kubectl + " wait --for=jsonpath=\"{.status.ready}\"=true KeosCluster "
            + cluster_name + " -n cluster-" + cluster_name + " --timeout 5m"
        )
        execute_command(command, False)

    command = kubectl + " wait deployment -n kube-system keoscluster-controller-manager --for=condition=Available --timeout=5m"
    try:
        run_command(command)
        print("[INFO] keoscluster-controller-manager is Available")
    except Exception as e:
        print("[ERROR] Failed to wait for keoscluster-controller-manager:", e)

    print("[INFO] Restoring cluster-autoscaler replicas")
    scale_cluster_autoscaler(cluster_autoscaler_replicas, config["dry_run"])

    if provider == "aws":
        ensure_mp_role_name(cluster_name, config["dry_run"])

    if provider == "azure":
        pin_cloud_provider_azure_ccm_to_current_minor(cluster_name, config["dry_run"])
        enable_azurefile_aznfs(config["dry_run"])

    # Last, with the cluster at its target version: the CA aws image is the one of Kubernetes 1.35.
    # Installed with 0 replicas: it must not run next to the clusterapi instance (known issue) until MachinePools are used.
    if eks_cluster_autoscaler_aws:
        print(f"[INFO] Installing chart cluster-autoscaler {common_charts['cluster-autoscaler']['version']} as {CLUSTER_AUTOSCALER_AWS_RELEASE} (cloudProvider aws, MachinePools, 0 replicas):", end=" ", flush=True)
        upgrade_chart(CLUSTER_AUTOSCALER_AWS_RELEASE, dict(common_charts["cluster-autoscaler"], chart="cluster-autoscaler", release_name=CLUSTER_AUTOSCALER_AWS_RELEASE))

    end_time = time.time()
    elapsed_time = end_time - start_time
    minutes, seconds = divmod(elapsed_time, 60)
    print("[INFO] Upgrade process finished successfully in " + str(int(minutes)) + " minutes and " + "{:.2f}".format(seconds) + " seconds")
    print("[INFO] Mode was: " + ("DRY-RUN (no changes were applied)" if config["dry_run"] else "REAL — changes were applied"))
