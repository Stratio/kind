/*
Copyright 2019 The Kubernetes Authors.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.
*/

// Package createworker implements the create worker action
package createworker

import (
	"bytes"
	"context"
	_ "embed"
	"fmt"
	"os"
	"regexp"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
	"sigs.k8s.io/kind/pkg/cluster/internal/create/actions"
	"sigs.k8s.io/kind/pkg/cluster/nodes"
	"sigs.k8s.io/kind/pkg/commons"
	"sigs.k8s.io/kind/pkg/errors"
	"sigs.k8s.io/kind/pkg/exec"
)

type action struct {
	vaultPassword      string
	descriptorPath     string
	moveManagement     bool
	avoidCreation      bool
	resume             bool
	keosCluster        commons.KeosCluster
	clusterCredentials commons.ClusterCredentials
	clusterConfig      *commons.ClusterConfig
}

type KeosRegistry struct {
	url                        string
	user                       string
	pass                       string
	registryType               string
	ecrPullThroughCacheEnabled bool
}

type HelmRegistry struct {
	URL  string
	User string
	Pass string
	Type string
}

const (
	kubeconfigPath           = "/kind/worker-cluster.kubeconfig"
	workKubeconfigPath       = ".kube/config"
	CAPILocalRepository      = "/root/.cluster-api/local-repository"
	cloudProviderBackupPath  = "/kind/backup/objects"
	localBackupPath          = "backup"
	manifestsPath            = "/kind/manifests"
	cniDefaultFile           = "/kind/manifests/default-cni.yaml"
	storageDefaultPath       = "/kind/manifests/default-storage.yaml"
	GKECoreDNSDeploymentPath = "/kind/manifests/coredns-deployment.yaml"
)

var PathsToBackupLocally = []string{
	cloudProviderBackupPath,
	"/kind/manifests",
}

var majorVersion = ""

//go:embed files/common/allow-all-egress_netpol.yaml
var allowCommonEgressNetPol string

//go:embed files/gcp/rbac-loadbalancing.yaml
var rbacInternalLoadBalancing string

//go:embed files/aws/aws-node_rbac.yaml
var rbacAWSNode string

// NewAction returns a new action for installing default CAPI
func NewAction(vaultPassword string, descriptorPath string, moveManagement bool, avoidCreation bool, resume bool, keosCluster commons.KeosCluster, clusterCredentials commons.ClusterCredentials, clusterConfig *commons.ClusterConfig) actions.Action {
	return &action{
		vaultPassword:      vaultPassword,
		descriptorPath:     descriptorPath,
		moveManagement:     moveManagement,
		avoidCreation:      avoidCreation,
		resume:             resume,
		keosCluster:        keosCluster,
		clusterCredentials: clusterCredentials,
		clusterConfig:      clusterConfig,
	}
}

// Execute runs the action
func (a *action) Execute(ctx *actions.ActionContext) error {
	var c string
	var err error
	var keosRegistry KeosRegistry
	var helmRegistry HelmRegistry
	var stopRefresher chan struct{}
	majorVersion = strings.Split(a.keosCluster.Spec.K8SVersion, ".")[1]

	// Get the target node
	n, err := ctx.GetNode()
	if err != nil {
		return err
	}

	pivoted := false
	if a.resume {
		state, err := commons.LoadCreateState()
		if err != nil {
			return err
		}
		pivoted = state != nil && state.Pivoted
		// A killed CLI does not stop what it started with docker exec: let an in-flight move end, stop the rest
		if err := waitInFlightMove(n, moveLeftoverWait); err != nil {
			return err
		}
		stopped, err := commons.ExecuteCommand(n, stopLeftovers, 1, 1)
		if err != nil {
			return errors.Wrap(err, "failed to stop the commands left running by the interrupted create")
		}
		if s := strings.TrimSpace(stopped); s != "" {
			ctx.Logger.V(0).Infof(" • Stopped what the interrupted create left running (also any kubectl opened by hand in %s): %s", n.String(), strings.ReplaceAll(s, "\n", ", "))
		}
		if err := releasePendingHelm(n, ""); err != nil {
			return err
		}
	}

	providerParams := ProviderParams{
		ClusterName:  a.keosCluster.Metadata.Name,
		Region:       a.keosCluster.Spec.Region,
		Managed:      a.keosCluster.Spec.ControlPlane.Managed,
		Credentials:  a.clusterCredentials.ProviderCredentials,
		GithubToken:  a.clusterCredentials.GithubToken,
		StorageClass: a.keosCluster.Spec.StorageClass,
		Capx:         a.clusterConfig.Spec.Capx,
	}

	providerBuilder := getBuilder(a.keosCluster.Spec.InfraProvider)
	infra := newInfra(providerBuilder)
	provider := infra.buildProvider(providerParams)

	ctx.Status.Start("Pulling initial Helm Charts 🧭")

	err = loginHelmRepo(n, a.keosCluster, a.clusterCredentials, &helmRegistry, infra, providerParams)
	if err != nil {
		return err
	}

	err = infra.pullProviderCharts(n, &a.clusterConfig.Spec, a.keosCluster.Spec, a.clusterCredentials)
	if err != nil {
		return err
	}

	ctx.Status.End(true)
	stepDone("pull-charts")

	for _, registry := range a.keosCluster.Spec.DockerRegistries {
		if registry.KeosRegistry {
			keosRegistry.url = registry.URL
			keosRegistry.registryType = registry.Type
			// check if ecr_pull_through_cache is set and enabled (default is false)
			// and type is ecr
			if registry.ECRPullThroughCacheEnabled && registry.Type == "ecr" {
				keosRegistry.ecrPullThroughCacheEnabled = true
			}
			continue
		}
	}

	if keosRegistry.registryType != "generic" {
		keosRegistry.user, keosRegistry.pass, err = infra.getRegistryCredentials(providerParams, keosRegistry.url)
		if err != nil {
			return errors.Wrap(err, "failed to get docker registry credentials")
		}
	} else {
		keosRegistry.user = a.clusterCredentials.KeosRegistryCredentials["User"]
		keosRegistry.pass = a.clusterCredentials.KeosRegistryCredentials["Pass"]
	}

	awsEKSEnabled := a.keosCluster.Spec.InfraProvider == "aws" && a.keosCluster.Spec.ControlPlane.Managed
	gcpGKEEnabled := a.keosCluster.Spec.InfraProvider == "gcp" && a.keosCluster.Spec.ControlPlane.Managed

	hasMachinePool := a.keosCluster.Spec.InfraProvider != "aws" && a.keosCluster.Spec.ControlPlane.Managed
	hasMachineDeployment := false
	if awsEKSEnabled {
		for _, wn := range a.keosCluster.Spec.WorkerNodes {
			if wn.NodeImage != "" {
				hasMachineDeployment = true
			} else {
				hasMachinePool = true
			}
		}
	}
	isMachinePool := hasMachinePool && !hasMachineDeployment

	var privateParams PrivateParams
	if a.clusterConfig != nil {
		privateParams = PrivateParams{
			KeosCluster: a.keosCluster,
			KeosRegUrl:  keosRegistry.url,
			Private:     a.clusterConfig.Spec.Private,
			CentralECR:  keosRegistry.ecrPullThroughCacheEnabled,
			HelmPrivate: a.clusterConfig.Spec.PrivateHelmRepo,
		}
	} else {
		privateParams = PrivateParams{
			KeosCluster: a.keosCluster,
			KeosRegUrl:  keosRegistry.url,
			Private:     false,
			CentralECR:  keosRegistry.ecrPullThroughCacheEnabled,
		}
	}

	// The CNI rewrite is not idempotent (the registry prefix contains docker.io): a marker skips it on resume
	if privateParams.Private && !kindFileExists(n, privateCNIMarker) {
		ctx.Status.Start("Installing Private CNI 🎖️")
		defer ctx.Status.End(false)

		c = `sed -i 's/@sha256:[[:alnum:]_-].*$//g' ` + cniDefaultFile
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return err
		}
		c = `sed -i 's|docker.io|` + commons.GetPrefixedRegistryURL("docker.io", keosRegistry.url, keosRegistry.ecrPullThroughCacheEnabled) + `|g' /kind/manifests/default-cni.yaml`

		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return err
		}
		c = `sed -i 's/{{ .PodSubnet }}/10.244.0.0\/16/g' /kind/manifests/default-cni.yaml`

		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return err
		}
		c = `cat /kind/manifests/default-cni.yaml | kubectl apply -f -`

		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return err
		}
		ctx.Status.End(true)

		ctx.Status.Start("Deleting local storage plugin 🎖️")
		defer ctx.Status.End(false)
		c = `kubectl delete -f ` + storageDefaultPath + ` --force --ignore-not-found && touch ` + privateCNIMarker

		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return err
		}
		ctx.Status.End(true)

	}

	chartsList := infra.getProviderCharts(&a.clusterConfig.Spec, a.keosCluster.Spec)

	ctx.Status.Start("Installing CAPx 🎖️")
	defer ctx.Status.End(false)

	for _, registry := range a.keosCluster.Spec.DockerRegistries {
		if registry.KeosRegistry {
			keosRegistry.url = registry.URL
			keosRegistry.registryType = registry.Type
			continue
		}
	}

	if keosRegistry.registryType != "generic" {
		keosRegistry.user, keosRegistry.pass, err = infra.getRegistryCredentials(providerParams, keosRegistry.url)
		if err != nil {
			return errors.Wrap(err, "failed to get docker registry credentials")
		}
	} else {
		keosRegistry.user = a.clusterCredentials.KeosRegistryCredentials["User"]
		keosRegistry.pass = a.clusterCredentials.KeosRegistryCredentials["Pass"]
	}

	// Create docker-registry secret for keos cluster
	c = "kubectl -n kube-system create secret docker-registry regcred" +
		" --docker-server=" + strings.Split(keosRegistry.url, "/")[0] +
		" --docker-username=" + keosRegistry.user +
		" --docker-password=" + keosRegistry.pass + applyCreated

	_, err = commons.ExecuteCommand(n, c, 5, 3)
	if err != nil {
		return errors.Wrap(err, "failed to create docker-registry secret")
	}

	if gcpGKEEnabled {

		infraComponents := CAPILocalRepository + "/infrastructure-" + provider.capxProvider + "/" + provider.capxVersion + "/infrastructure-components.yaml"

		// Create provider-system namespace
		c = "kubectl create namespace " + provider.capxName + "-system" + applyCreated

		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to create "+provider.capxName+"-system namespace")
		}

		// Create docker-registry secret in provider-system namespace
		c = "kubectl create secret docker-registry regcred" +
			" --docker-server=" + strings.Split(keosRegistry.url, "/")[0] +
			" --docker-username=" + keosRegistry.user +
			" --docker-password=" + keosRegistry.pass +
			" --namespace=" + provider.capxName + "-system" + applyCreated

		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to create docker-registry secret")
		}

		// Add imagePullSecrets to infrastructure-components.yaml
		c = "grep -q 'name: regcred' " + infraComponents + " || sed -i '/containers:/i\\      imagePullSecrets:\\n      - name: regcred' " + infraComponents

		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to add imagePullSecrets to infrastructure-components.yaml")
		}
	}

	certManagerVersion := getChartVersion(a.clusterConfig.Spec.Charts, "cert-manager")
	if certManagerVersion == "" {
		return errors.New("Cert manager helm chart version cannot be found ")
	}
	err = provider.deployCertManager(n, keosRegistry.url, "", privateParams, make(map[string]commons.ChartEntry))
	if err != nil {
		return err
	}

	// clusterctl.yaml is appended to: guard each block so a resume does not duplicate it
	c = "grep -q '^cert-manager:' /root/.cluster-api/clusterctl.yaml || { echo \"cert-manager:\" >> /root/.cluster-api/clusterctl.yaml && " +
		"echo \"  version: " + certManagerVersion + "\" >> /root/.cluster-api/clusterctl.yaml; }"

	_, err = commons.ExecuteCommand(n, c, 5, 3)
	if err != nil {
		return errors.Wrap(err, "failed to set cert-manager version in clusterctl config")
	}

	if privateParams.Private {

		k8sRegUrl := commons.GetPrefixedRegistryURL("registry.k8s.io", keosRegistry.url, keosRegistry.ecrPullThroughCacheEnabled)
		c = "grep -q '^images:' /root/.cluster-api/clusterctl.yaml || { echo \"images:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  cluster-api:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + k8sRegUrl + "/cluster-api\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    tag: " + a.clusterConfig.Spec.Capx.CAPI_Version + "\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  bootstrap-kubeadm:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + k8sRegUrl + "/cluster-api\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    tag: " + a.clusterConfig.Spec.Capx.CAPI_Version + "\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  control-plane-kubeadm:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + k8sRegUrl + "/cluster-api\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    tag: " + a.clusterConfig.Spec.Capx.CAPI_Version + "\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  infrastructure-aws:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + k8sRegUrl + "/cluster-api-aws\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    tag: " + a.clusterConfig.Spec.Capx.CAPA_Image_version + "\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  infrastructure-gcp:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + keosRegistry.url + "/stratio\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    tag: " + a.clusterConfig.Spec.Capx.CAPG_Image_version + "\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  infrastructure-azure/cluster-api-azure-controller:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + k8sRegUrl + "/cluster-api-azure\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    tag: " + a.clusterConfig.Spec.Capx.CAPZ_Image_version + "\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  infrastructure-azure/azureserviceoperator:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + keosRegistry.url + "/k8s\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  infrastructure-azure/kube-rbac-proxy:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + keosRegistry.url + "/kubebuilder\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  infrastructure-azure/nmi:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + keosRegistry.url + "/oss/azure/aad-pod-identity\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  cert-manager:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + commons.GetPrefixedRegistryURL("quay.io", keosRegistry.url, keosRegistry.ecrPullThroughCacheEnabled) + "/jetstack\" >> /root/.cluster-api/clusterctl.yaml; }"
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to add private image registry clusterctl config")
		}

		c = `sed -i 's/@sha256:[[:alnum:]_-].*$//g' /root/.cluster-api/local-repository/infrastructure-gcp/` + a.clusterConfig.Spec.Capx.CAPG_Version + `/infrastructure-components.yaml`
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return err
		}
	} else if gcpGKEEnabled {
		c = "grep -q '^images:' /root/.cluster-api/clusterctl.yaml || { echo \"images:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"  infrastructure-gcp:\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    repository: " + keosRegistry.url + "/stratio\" >> /root/.cluster-api/clusterctl.yaml && " +
			"echo \"    tag: " + a.clusterConfig.Spec.Capx.CAPG_Image_version + "\" >> /root/.cluster-api/clusterctl.yaml; }"

		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to overwrite image registry clusterctl config")
		}
	}

	err = provider.installCAPXLocal(n, *a.clusterConfig, providerParams)
	if err != nil {
		return err
	}

	capiClustersNamespace := "cluster-" + a.keosCluster.Metadata.Name

	ctx.Status.End(true) // End Installing CAPx
	stepDone("capx")

	ctx.Status.Start("Generating secrets file 📝🗝️")
	defer ctx.Status.End(false)

	err = commons.EnsureSecretsFile(a.keosCluster.Spec, a.vaultPassword, a.clusterCredentials)
	if err != nil {
		return errors.Wrap(err, "failed to ensure the secrets file")
	}

	err = commons.RewriteDescriptorFile(a.descriptorPath)
	if err != nil {
		return errors.Wrap(err, "failed to rewrite the descriptor file")
	}

	defer ctx.Status.End(true) // End Generating secrets file

	// Create namespace for CAPI clusters (it must exists)
	c = "kubectl create ns " + capiClustersNamespace + applyCreated

	_, err = commons.ExecuteCommand(n, c, 5, 3)
	if err != nil {
		return errors.Wrap(err, "failed to create cluster's Namespace")
	}
	stepDone("secrets")

	// Create the allow-all-egress network policy file in the container
	allowCommonEgressNetPolPath := "/kind/allow-all-egress_netpol.yaml"
	c = "echo \"" + allowCommonEgressNetPol + "\" > " + allowCommonEgressNetPolPath

	_, err = commons.ExecuteCommand(n, c, 5, 3)
	if err != nil {
		return errors.Wrap(err, "failed to write the allow-all-egress network policy")
	}

	handover := operatorHandover{provider, privateParams, keosRegistry, helmRegistry, providerParams.Credentials["RoleARN"]}
	installOperator := true
	if a.resume && !pivoted {
		pivoted, installOperator, err = bootstrapMoveState(n, capiClustersNamespace, a.keosCluster.Metadata.Name)
		if err != nil {
			return err
		}
		// A move can finish after the CLI that started it was killed, before the state recorded it
		if pivoted {
			stepDone("move", func(s *commons.CreateState) { s.Pivoted = true })
		}
	}

	// A moved or half-moved Cluster must not meet an operator in the bootstrap: it would render the CAPI objects again
	if installOperator && !pivoted {
		ctx.Status.Start("Installing keos cluster operator 💻")
		defer ctx.Status.End(false)

		err = provider.deployClusterOperator(n, privateParams, a.clusterCredentials, keosRegistry, a.clusterConfig, "", true, helmRegistry)
		if err != nil {
			return errors.Wrap(err, "failed to deploy cluster operator")
		}

		defer ctx.Status.End(true) // End installing keos cluster operator
	}

	if !a.avoidCreation && pivoted {
		// The CAPI objects already live in the workload cluster: only adoption, post-install and the descriptor remain
		if err := checkWorkloadAccess(n); err != nil {
			// EKS/GKE tokens expire and nothing refreshes them after the pivot: mint one with the deploy credentials
			refresh := a.workloadTokenRefresh(n)
			if refresh == nil {
				return err
			}
			if err := commons.EnsureKubeconfigAccess(n, kubeconfigPath, refresh); err != nil {
				return err
			}
		}
		// The host copy is written only before the pivot: give it the kubeconfig that just reached the cluster
		if err := saveHostKubeconfig(n); err != nil {
			return err
		}
		// clusterctl deletes the source before it unpauses the target: a move stopped in between leaves it paused
		if a.resume {
			for _, c := range unpauseMovedCommands(kubeconfigPath, capiClustersNamespace, a.keosCluster.Metadata.Name) {
				if _, err := commons.ExecuteCommand(n, c, 5, 3); err != nil {
					return errors.Wrap(err, "failed to unpause the moved Cluster in the workload cluster")
				}
			}
		}
		if err := a.afterPivot(ctx, n, infra, capiClustersNamespace, handover); err != nil {
			return err
		}
	} else if !a.avoidCreation {
		if a.keosCluster.Spec.InfraProvider == "aws" && a.keosCluster.Spec.Security.AWS.CreateIAM {
			ctx.Status.Start("[CAPA] Ensuring IAM security 👮")
			defer ctx.Status.End(false)

			err = createCloudFormationStack(n, provider.capxEnvVars, a.keosCluster.Spec.Security.AWS.NodegroupExtraPolicyARN, a.keosCluster.Spec.ControlPlane.Managed)
			if err != nil {
				return errors.Wrap(err, "failed to create the IAM security")
			}
			ctx.Status.End(true)
		}

		ctx.Status.Start("Creating the workload cluster 💥")
		defer ctx.Status.End(false)

		// From here a failure keeps the bootstrap container: the operator starts creating cloud resources
		stepDone("keoscluster-applied", func(s *commons.CreateState) { s.CloudResources = true })

		// Applied once: the operator fills ClusterConfig spec.charts and its webhook refuses that change on a resume
		if a.clusterConfig != nil {
			// Apply cluster manifests
			c = applyIfAbsent(manifestsPath + "/clusterconfig.yaml")
			_, err = commons.ExecuteCommand(n, c, 5, 5)
			if err != nil {
				return errors.Wrap(err, "failed to apply clusterconfig manifests")
			}
		}

		// Apply cluster manifests
		c = applyIfAbsent(manifestsPath + "/keoscluster.yaml")
		_, err = commons.ExecuteCommand(n, c, 10, 5)
		if err != nil {
			return errors.Wrap(err, "failed to apply keoscluster manifests")
		}

		c = "kubectl -n " + capiClustersNamespace + " get cluster " + a.keosCluster.Metadata.Name
		_, err = commons.ExecuteCommand(n, c, 25, 5)
		if err != nil {
			return errors.Wrap(err, "failed to wait for cluster")
		}

		// Wait for the control plane initialization. Not on the ControlPlaneInitialized condition: CAPI keeps its
		// observedGeneration from the first reconcile, and kubectl 1.35 ignores it once a resume re-applies the chart.
		c = "kubectl -n " + capiClustersNamespace + " wait --for=jsonpath='{.status.initialization.controlPlaneInitialized}'=true --timeout=25m cluster " + a.keosCluster.Metadata.Name
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to create the workload cluster")
		}

		ctx.Status.End(true) // End Creating the workload cluster
		stepDone("workload-cluster")

		ctx.Status.Start("Saving the workload cluster kubeconfig 📝")
		defer ctx.Status.End(false)

		// Get the workload cluster kubeconfig
		c = "clusterctl -n " + capiClustersNamespace + " get kubeconfig " + a.keosCluster.Metadata.Name + " | tee " + kubeconfigPath

		const (
			retries = 6                // 6 reintentos
			delay   = 10 * time.Second // 10 segundos de espera
		)

		var kubeconfig string
		var err error

		for i := 0; i < retries; i++ {
			kubeconfig, err = commons.ExecuteCommand(n, c, 5, 3)
			if err == nil && kubeconfig != "" {
				break
			}
			time.Sleep(delay)
		}

		if err != nil || kubeconfig == "" {
			return errors.Wrap(err, "failed to get workload cluster kubeconfig after multiple retries")
		}

		// Create worker-kubeconfig secret for keos cluster
		c = "kubectl -n " + capiClustersNamespace + " create secret generic worker-kubeconfig --from-file " + kubeconfigPath + applyCreated
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to create worker-kubeconfig secret")
		}

		if err := writeHostKubeconfig(kubeconfig); err != nil {
			return err
		}
		ctx.Status.End(true) // End Saving the workload cluster kubeconfig
		stepDone("kubeconfig")

		// Only now: the workload token saved by the interrupted create may have expired
		if a.resume {
			// a move stopped halfway leaves the Cluster paused: CAPA/CAPG stop renewing the token in the kubeconfig secret
			if err := commons.EnsureKubeconfigAccess(n, kubeconfigPath, a.workloadTokenRefresh(n)); err != nil {
				return errors.Wrap(err, "cannot reach the workload cluster with "+kubeconfigPath)
			}
			// the host copy above came from that stale secret: give it the kubeconfig that just reached the cluster
			if err := saveHostKubeconfig(n); err != nil {
				return err
			}
			if err := setFluxSuspendedForReplay(n, kubeconfigPath, true); err != nil {
				return err
			}
			if err := releasePendingHelm(n, kubeconfigPath); err != nil {
				return err
			}
		}

		// Start kubeconfig refresher in background
		stopRefresher = make(chan struct{})
		go commons.StartKubeconfigRefresher(n, capiClustersNamespace, a.keosCluster.Metadata.Name, kubeconfigPath, stopRefresher, a.workloadTokenRefresh(n))

		// Install unmanaged cluster addons
		if !a.keosCluster.Spec.ControlPlane.Managed {

			ctx.Status.Start("Installing cloud-provider in workload cluster ☁️")
			defer ctx.Status.End(false)

			err = infra.installCloudProvider(n, kubeconfigPath, privateParams)
			if err != nil {
				return errors.Wrap(err, "failed to install external cloud-provider in workload cluster")
			}

			ctx.Status.End(true) // End Installing cloud-provider in workload cluster
		}
		if !a.keosCluster.Spec.ControlPlane.Managed || a.keosCluster.Spec.InfraProvider == "aws" {
			ctx.Status.Start("Installing Calico in workload cluster 🔌")
			defer ctx.Status.End(false)

			err = installCalico(n, kubeconfigPath, privateParams, awsEKSEnabled, false)

			if err != nil {
				return errors.Wrap(err, "failed to install Calico in workload cluster")
			}

			ctx.Status.End(true) // End Installing Calico in workload cluster
		}

		ctx.Status.Start("Preparing nodes in workload cluster 📦")
		defer ctx.Status.End(false)

		if awsEKSEnabled {
			c = "kubectl -n capa-system rollout restart deployment capa-controller-manager"
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to reload capa-controller-manager")
			}
			c = "kubectl -n capa-system rollout status deployment capa-controller-manager"
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to wait for capa-controller-manager")
			}
			// Patch aws-node clusterrole with the required permissions
			// https://github.com/aws/amazon-vpc-cni-k8s?tab=readme-ov-file#annotate_pod_ip-v193
			rbacAWSNodePath := "/kind/aws-node_rbac.yaml"

			// Deploy Kubernetes additional RBAC aws node
			c = "echo \"" + rbacAWSNode + "\" > " + rbacAWSNodePath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to write the kubernetes additional RBAC aws node")
			}
			c = "kubectl --kubeconfig " + kubeconfigPath + " apply -f " + rbacAWSNodePath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to apply the kubernetes additional RBAC aws node")
			}

		}

		if hasMachinePool {
			// Wait for all the machine pools to be ready. v1beta2 MachinePools publish no aggregate
			// condition, so read the v1beta1 set CAPI keeps until v1beta1 is removed (CAPI v1.16).
			c = "kubectl -n " + capiClustersNamespace + " wait --for=jsonpath='{.status.deprecated.v1beta1.conditions[?(@.type==\"Ready\")].status}'=True --timeout=15m --all mp"
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to create the worker Cluster")
			}
			// Wait for container metrics to be available
			c = "kubectl --kubeconfig " + kubeconfigPath + " -n kube-system rollout status deployment -l k8s-app=metrics-server --timeout=90s"
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to wait for container metrics to be available")
			}
		}
		if hasMachineDeployment {
			// Wait for all the machine deployments to be ready
			c = "kubectl -n " + capiClustersNamespace + " wait --for=condition=Available --timeout=15m --all md"

			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to create the worker Cluster")
			}
		}

		if !a.keosCluster.Spec.ControlPlane.Managed && *a.keosCluster.Spec.ControlPlane.HighlyAvailable {
			// Wait for all control planes to be ready
			c = "kubectl -n " + capiClustersNamespace +
				" wait --for=jsonpath=\"{.status.readyReplicas}\"=3" +
				" --timeout 10m kubeadmcontrolplanes " + a.keosCluster.Metadata.Name + "-control-plane"
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to create the worker Cluster")
			}
		}

		ctx.Status.End(true) // End Preparing nodes in workload cluster
		stepDone("nodes")

		if gcpGKEEnabled {
			ctx.Status.Start("Enabling CoreDNS as DNS server 📡")
			defer ctx.Status.End(false)

			coreDNSPrivateParams := privateParams
			coreDNSPrivateParams.KeosRegUrl = commons.GetPrefixedRegistryURL("registry.k8s.io", privateParams.KeosRegUrl, privateParams.CentralECR)
			gcpCoreDNSTemplate, err := getManifest(a.keosCluster.Spec.InfraProvider, "coredns_deployment.tmpl", majorVersion, coreDNSPrivateParams)

			coreDNSTemplate := "/kind/coredns-configmap.yaml"
			coreDNSConfigmap, err := getManifest(a.keosCluster.Spec.InfraProvider, "coredns_configmap.tmpl", majorVersion, a.keosCluster.Spec)
			if err != nil {
				return errors.Wrap(err, "failed to get CoreDNS file")
			}
			c = "echo '" + coreDNSConfigmap + "' > " + coreDNSTemplate
			_, err = commons.ExecuteCommand(n, c, 3, 5)
			if err != nil {
				return errors.Wrap(err, "failed to create CoreDNS configmap file")
			}
			c = "kubectl --kubeconfig " + kubeconfigPath + " apply -f " + coreDNSTemplate
			_, err = commons.ExecuteCommand(n, c, 3, 5)
			if err != nil {
				return errors.Wrap(err, "failed to apply CoreDNS configmap")
			}

			c := "echo '" + gcpCoreDNSTemplate + "' > " + GKECoreDNSDeploymentPath
			_, err = commons.ExecuteCommand(n, c, 3, 5)
			if err != nil {
				return errors.Wrap(err, "failed to create CoreDNS deployment and RBAC file")
			}
			c = "kubectl --kubeconfig " + kubeconfigPath + " apply -f " + GKECoreDNSDeploymentPath
			_, err = commons.ExecuteCommand(n, c, 3, 5)
			if err != nil {
				return errors.Wrap(err, "failed to apply CoreDNS deployment and RBAC")
			}
			c = "kubectl --kubeconfig " + kubeconfigPath + " -n kube-system rollout status deploy/coredns --timeout=3m"
			_, err = commons.ExecuteCommand(n, c, 3, 5)
			if err != nil {
				return errors.Wrap(err, "failed to wait for the CoreDNS deployment to be ready")
			}

			c = "kubectl --kubeconfig " + kubeconfigPath + " scale deployment kube-dns-autoscaler -n kube-system --replicas=0"
			_, err = commons.ExecuteCommand(n, c, 3, 5)
			if err != nil {
				return errors.Wrap(err, "failed to disable kube-dns-autoscaler deployment")
			}
			c = "kubectl --kubeconfig " + kubeconfigPath + " scale deployment kube-dns -n kube-system --replicas=0"
			_, err = commons.ExecuteCommand(n, c, 3, 5)
			if err != nil {
				return errors.Wrap(err, "failed to disable kube-dns deployment")
			}
		}

		// Ensure CoreDNS replicas are assigned to different nodes
		// once more than 2 control planes or workers are running
		c = "kubectl --kubeconfig " + kubeconfigPath + " -n kube-system rollout restart deployment coredns"
		_, err = commons.ExecuteCommand(n, c, 3, 5)
		if err != nil {
			return errors.Wrap(err, "failed to restart coredns deployment")
		}

		// Wait for CoreDNS deployment to be ready
		c = "kubectl --kubeconfig " + kubeconfigPath + " -n kube-system rollout status deployment coredns"
		_, err = commons.ExecuteCommand(n, c, 3, 5)
		if err != nil {
			return errors.Wrap(err, "failed to wait for coredns ready")
		}

		ctx.Status.Start("Installing CAPx in workload cluster 🎖️")
		defer ctx.Status.End(false)
		err = provider.deployCertManager(n, keosRegistry.url, kubeconfigPath, privateParams, chartsList)
		if err != nil {
			return err
		}

		err = provider.installCAPXWorker(n, a.keosCluster, *a.clusterConfig, kubeconfigPath)
		if err != nil {
			return err
		}

		err = provider.configCAPIWorker(n, a.keosCluster, kubeconfigPath)
		if err != nil {
			return err
		}
		ctx.Status.End(true) // End Installing CAPx in workload cluster
		stepDone("capx-workload")

		if !a.clusterConfig.Spec.GitOpsEnabled {
			ctx.Status.Start("Configuring Flux in workload cluster 🧭")
			defer ctx.Status.End(false)

			err = configureFlux(n, kubeconfigPath, privateParams, helmRegistry, a.keosCluster.Spec, chartsList)
			if err != nil {
				return errors.Wrap(err, "failed to install Flux in workload cluster")
			}
			ctx.Status.End(true) // End Installing Flux in workload cluster

			// Annotate Flux ServiceAccount for GCP Workload Identity
			if gcpGKEEnabled {
				// Read service_accounts["flux"] from YAML descriptor
				descriptorRaw, err := os.ReadFile(a.descriptorPath)
				if err != nil {
					fmt.Println("WARNING: Could not read descriptor for WI Flux annotation:", err)
				} else {
					manifests := strings.Split(string(descriptorRaw), "---\n")
					fluxSAEmail := ""

					for _, mf := range manifests {
						if strings.Contains(mf, "kind: KeosCluster") {
							var kc commons.KeosCluster
							if err := yaml.Unmarshal([]byte(mf), &kc); err == nil {
								if kc.Spec.ControlPlane.Gcp.ClusterSecurity != nil &&
									kc.Spec.ControlPlane.Gcp.ClusterSecurity.WorkloadIdentityConfig != nil {

									fluxSAEmail =
										kc.Spec.ControlPlane.Gcp.ClusterSecurity.WorkloadIdentityConfig.
											ServiceAccounts["flux"]
								}
							}
							break
						}
					}

					if fluxSAEmail != "" {
						ctx.Status.Start("Annotating Flux ServiceAccount for Workload Identity 🔐")

						annotateCmd := fmt.Sprintf(
							"kubectl --kubeconfig %s annotate serviceaccount source-controller --overwrite "+
								"iam.gke.io/gcp-service-account=%s -n kube-system",
							kubeconfigPath,
							fluxSAEmail,
						)

						_, err = commons.ExecuteCommand(n, annotateCmd, 5, 3)
						if err != nil {
							return errors.Wrap(err, "failed to annotate Flux serviceaccount for Workload Identity")
						}

						ctx.Status.End(true)
					} else {
						// Flux service account not found in descriptor — skipping annotation
					}
				}
			}

			ctx.Status.Start("Reconciling the existing Helm charts in workload cluster 🧲")
			defer ctx.Status.End(false)

			// From here Flux upgrades the releases and the step waits for their HelmReleases to be ready
			if a.resume {
				if err := setFluxSuspendedForReplay(n, kubeconfigPath, false); err != nil {
					return err
				}
			}
			err = reconcileCharts(n, kubeconfigPath, privateParams, a.keosCluster.Spec, chartsList)
			if err != nil {
				return errors.Wrap(err, "failed to reconcile with Flux the existing Helm charts in workload cluster")
			}
			ctx.Status.End(true) // End Installing Flux in workload cluster
		}

		ctx.Status.Start("Enabling workload cluster's self-healing 🏥")
		defer ctx.Status.End(false)

		err = enableSelfHealing(n, a.keosCluster, capiClustersNamespace, a.clusterConfig)
		if err != nil {
			return errors.Wrap(err, "failed to enable workload cluster's self-healing")
		}

		ctx.Status.End(true) // End Enabling workload cluster's self-healing

		ctx.Status.Start("Configuring Network Policy Engine in workload cluster 🚧")
		defer ctx.Status.End(false)

		if !a.keosCluster.Spec.ControlPlane.Managed || a.keosCluster.Spec.InfraProvider == "aws" {
			// Allow egress in tigera-operator namespace
			c = "kubectl --kubeconfig " + kubeconfigPath + " -n tigera-operator apply -f " + allowCommonEgressNetPolPath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to apply tigera-operator egress NetworkPolicy")
			}

			// Allow egress in calico-system namespace
			c = "kubectl --kubeconfig " + kubeconfigPath + " -n " + "calico-system" + " apply -f " + allowCommonEgressNetPolPath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to apply calico-system egress NetworkPolicy")
			}
		}

		// Allow egress in CAPX's Namespace
		c = "kubectl --kubeconfig " + kubeconfigPath + " -n " + provider.capxName + "-system apply -f " + allowCommonEgressNetPolPath
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to apply CAPX's NetworkPolicy in workload cluster")
		}

		capiDeployments := []struct {
			name      string
			namespace string
		}{
			{name: "capi-controller-manager", namespace: "capi-system"},
			{name: "capi-kubeadm-control-plane-controller-manager", namespace: "capi-kubeadm-control-plane-system"},
			{name: "capi-kubeadm-bootstrap-controller-manager", namespace: "capi-kubeadm-bootstrap-system"},
		}
		allowedNamePattern := regexp.MustCompile(`^capi-kubeadm-(control-plane|bootstrap)-controller-manager$`)

		// Allow egress in CAPI's Namespaces
		for _, deployment := range capiDeployments {
			if !provider.capxManaged || (provider.capxManaged && !allowedNamePattern.MatchString(deployment.name)) {
				c = "kubectl --kubeconfig " + kubeconfigPath + " -n " + deployment.namespace + " apply -f " + allowCommonEgressNetPolPath
				_, err = commons.ExecuteCommand(n, c, 5, 3)
				if err != nil {
					return errors.Wrap(err, "failed to apply CAPI's egress NetworkPolicy in namespace "+deployment.namespace)
				}
			}
		}

		// Allow egress in cert-manager Namespace
		c = "kubectl --kubeconfig " + kubeconfigPath + " -n cert-manager apply -f " + allowCommonEgressNetPolPath
		_, err = commons.ExecuteCommand(n, c, 5, 3)

		if err != nil {
			return errors.Wrap(err, "failed to apply cert-manager's NetworkPolicy")
		}

		// Allow egress in kube-system Namespace
		c = "kubectl --kubeconfig " + kubeconfigPath + " -n kube-system apply -f " + allowCommonEgressNetPolPath
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to apply kube-system egress NetworkPolicy")
		}

		if a.keosCluster.Spec.InfraProvider != "azure" {
			// Set the deny-all-traffic-to-imds and allow-selected-namespace-to-imds as the default global network policy
			// Create the allow and deny (global) network policy file in the container
			denyallEgressIMDSGNetPolPath := "/kind/deny-all-egress-imds_gnetpol.yaml"
			allowCAPXEgressIMDSGNetPolPath := "/kind/allow-egress-imds_gnetpol.yaml"

			denyEgressIMDSGNetPol, err := provider.getDenyAllEgressIMDSGNetPol()
			if err != nil {
				return err
			}

			c = "echo \"" + denyEgressIMDSGNetPol + "\" > " + denyallEgressIMDSGNetPolPath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to write the deny-all-traffic-to-"+a.keosCluster.Spec.InfraProvider+"-imds global network policy")
			}
			allowEgressIMDSGNetPol, err := provider.getAllowCAPXEgressIMDSGNetPol()
			if err != nil {
				return err
			}

			c = "echo \"" + allowEgressIMDSGNetPol + "\" > " + allowCAPXEgressIMDSGNetPolPath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to write the allow-traffic-to-"+a.keosCluster.Spec.InfraProvider+"-imds-capa global network policy")
			}

			// Deny CAPX egress to AWS IMDS
			c = "kubectl --kubeconfig " + kubeconfigPath + " apply -f " + denyallEgressIMDSGNetPolPath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to apply deny IMDS traffic GlobalNetworkPolicy")
			}

			// Allow CAPX egress to AWS IMDS
			c = "kubectl --kubeconfig " + kubeconfigPath + " apply -f " + allowCAPXEgressIMDSGNetPolPath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to apply allow CAPX as egress GlobalNetworkPolicy")
			}
		}

		ctx.Status.End(true) // End Configuring Network Policy Engine in workload cluster

		if !a.keosCluster.Spec.ControlPlane.Managed {

			ctx.Status.Start("Installing CSI in workload cluster 💾")
			defer ctx.Status.End(false)

			err = infra.installCSI(n, kubeconfigPath, privateParams, providerParams, chartsList)
			if err != nil {
				return errors.Wrap(err, "failed to install CSI in workload cluster")
			}

			ctx.Status.End(true)

		}

		ctx.Status.Start("Installing StorageClass in workload cluster 💾")
		defer ctx.Status.End(false)

		err = infra.configureStorageClass(n, kubeconfigPath)
		if err != nil {
			return errors.Wrap(err, "failed to configure StorageClass in workload cluster")
		}
		ctx.Status.End(true) // End Installing StorageClass in workload cluster

		if !a.clusterConfig.Spec.GitOpsEnabled {
			if a.keosCluster.Spec.DeployAutoscaler && (!isMachinePool || awsEKSEnabled) {
				ctx.Status.Start("Installing cluster-autoscaler in workload cluster 💻")
				defer ctx.Status.End(false)

				err = deployClusterAutoscaler(n, chartsList, privateParams, capiClustersNamespace, a.moveManagement)
				if err != nil {
					return errors.Wrap(err, "failed to install cluster-autoscaler in workload cluster")
				}

				ctx.Status.End(true) // End Installing cluster-autoscaler in workload cluster
			}

			// It copies the values of the bootstrap release, which a move killed midway already uninstalled
			if installOperator {
				ctx.Status.Start("Installing keos cluster operator in workload cluster 💻")
				defer ctx.Status.End(false)

				err = provider.deployClusterOperator(n, privateParams, a.clusterCredentials, keosRegistry, a.clusterConfig, kubeconfigPath, true, helmRegistry)
				if err != nil {
					return errors.Wrap(err, "failed to deploy cluster operator in workload cluster")
				}

				ctx.Status.End(true) // Installing keos cluster operator in workload cluster
			}
		}

		// Apply custom CoreDNS configuration
		if len(a.keosCluster.Spec.Dns.Forwarders) > 0 && (!awsEKSEnabled || !gcpGKEEnabled) {
			ctx.Status.Start("Customizing CoreDNS configuration 🪡")
			defer ctx.Status.End(false)

			err = customCoreDNS(n, a.keosCluster)
			if err != nil {
				return errors.Wrap(err, "failed to customized CoreDNS configuration")
			}

			ctx.Status.End(true) // End Customizing CoreDNS configuration
		}

		if provider.capxProvider == "gcp" {
			// XXX Ref kubernetes/kubernetes#86793 Starting from v1.18, gcp cloud-controller-manager requires RBAC to patch,update service/status (in-tree)
			ctx.Status.Start("Creating Kubernetes RBAC for internal loadbalancing 🔐")
			defer ctx.Status.End(false)

			requiredInternalNginx, err := infra.internalNginx(providerParams, a.keosCluster.Spec.Networks)
			if err != nil {
				return err
			}

			if requiredInternalNginx {
				rbacInternalLoadBalancingPath := "/kind/internalloadbalancing_rbac.yaml"

				// Deploy Kubernetes RBAC internal loadbalancing
				c = "echo \"" + rbacInternalLoadBalancing + "\" > " + rbacInternalLoadBalancingPath
				_, err = commons.ExecuteCommand(n, c, 5, 3)
				if err != nil {
					return errors.Wrap(err, "failed to write the kubernetes RBAC internal loadbalancing")
				}

				c = "kubectl --kubeconfig " + kubeconfigPath + " apply -f " + rbacInternalLoadBalancingPath
				_, err = commons.ExecuteCommand(n, c, 5, 3)
				if err != nil {
					return errors.Wrap(err, "failed to the kubernetes RBAC internal loadbalancing")
				}
			}
			ctx.Status.End(true) // End Creating Kubernetes RBAC for internal loadbalancing
		}

		if !a.clusterConfig.Spec.GitOpsEnabled {
			if awsEKSEnabled && a.clusterConfig.Spec.EKSLBController {
				ctx.Status.Start("Installing AWS LB controller in workload cluster ⚖️")
				defer ctx.Status.End(false)
				err = installLBController(n, kubeconfigPath, privateParams, providerParams, chartsList)

				if err != nil {
					return errors.Wrap(err, "failed to install AWS LB controller in workload cluster")
				}
				ctx.Status.End(true) // End Installing AWS LB controller in workload cluster
			}
		}

		// Also when the Flux step did not run: no HelmRelease stays suspended by the replay
		if a.resume {
			if err := setFluxSuspendedForReplay(n, kubeconfigPath, false); err != nil {
				return err
			}
		}

		// Create cloud-provisioner Objects backup
		ctx.Status.Start("Creating cloud-provisioner Objects backup 🗄️")
		defer ctx.Status.End(false)

		srcPaused := false
		if a.resume {
			if _, srcPaused, err = clusterMoveState(n, "", capiClustersNamespace, a.keosCluster.Metadata.Name); err != nil {
				return err
			}
		}
		if !skipBackup(a.resume, srcPaused) {
			// Start from empty dirs: --from-directory restores every file, including those of objects deleted since
			newBackupPath := localBackupPath + ".new"
			if err := os.RemoveAll(newBackupPath); err != nil {
				return errors.Wrap(err, "failed to clean the local backup directory")
			}
			if err := os.MkdirAll(newBackupPath, 0755); err != nil {
				return errors.Wrap(err, "failed to create local backup directory")
			}

			c = "rm -rf " + cloudProviderBackupPath + " && mkdir -p " + cloudProviderBackupPath + " && chmod -R 0755 " + cloudProviderBackupPath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to create cloud-provisioner backup directory")
			}

			c = "clusterctl move -n " + capiClustersNamespace + " --to-directory " + cloudProviderBackupPath
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to backup cloud-provisioner Objects")
			}

			for _, path := range PathsToBackupLocally {
				raw := bytes.Buffer{}
				cmd := exec.CommandContext(context.Background(), "sh", "-c", "docker cp "+n.String()+":"+path+" "+newBackupPath)
				if err := cmd.SetStdout(&raw).Run(); err != nil {
					return errors.Wrap(err, "failed to copy "+path+" to local host")
				}
			}
			// The previous backup is only replaced once the new one is complete
			if err := replaceDir(newBackupPath, localBackupPath); err != nil {
				return errors.Wrap(err, "failed to replace the local backup directory")
			}
		}

		ctx.Status.End(true)
		stepDone("backup")

		if !a.moveManagement {
			ctx.Status.Start("Moving the management role 🗝️")
			defer ctx.Status.End(false)

			c = "if helm status cluster-operator -n kube-system >/dev/null 2>&1; then helm uninstall cluster-operator -n kube-system; fi"
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "Uninstalling cluster-operator")
			}

			// Create namespace, if not exists, for CAPI clusters in worker cluster
			c = "kubectl --kubeconfig " + kubeconfigPath + " get ns " + capiClustersNamespace
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				c = "kubectl --kubeconfig " + kubeconfigPath + " create ns " + capiClustersNamespace
				_, err = commons.ExecuteCommand(n, c, 5, 3)
				if err != nil {
					return errors.Wrap(err, "failed to create manifests Namespace")
				}
			}

			// Pivot management role to worker cluster
			moved, err := movePrecheck(n, capiClustersNamespace, a.keosCluster.Metadata.Name)
			if err != nil {
				return err
			}
			if !moved {
				c = "clusterctl move -n " + capiClustersNamespace + " --to-kubeconfig " + kubeconfigPath
				_, err = commons.ExecuteCommand(n, c, 5, 3)
				if err != nil {
					return errors.Wrap(err, "failed to pivot management role to worker cluster")
				}
			}
			stepDone("move", func(s *commons.CreateState) { s.Pivoted = true })

			ctx.Status.End(true) // End Moving the management role
		}

		if err := a.afterPivot(ctx, n, infra, capiClustersNamespace, handover); err != nil {
			return err
		}
	}

	ctx.Status.Start("Generating the KEOS descriptor 📝")
	defer ctx.Status.End(false)

	err = createKEOSDescriptor(a.keosCluster, scName)
	if err != nil {
		return err
	}

	err = override_vars(ctx, providerParams, a.keosCluster.Spec.Networks, infra, a.clusterConfig.Spec)
	if err != nil {
		return err
	}
	ctx.Status.End(true) // End Generating KEOS descriptor
	stepDone(commons.CreateStepDescriptor)

	// Stop kubeconfig refresher if it was started
	if stopRefresher != nil {
		close(stopRefresher)
	}

	return nil
}

// afterPivot hands the KeosCluster over to the operator in the workload cluster and runs the post-install steps (also
// the whole work of a resumed, already pivoted create).
func (a *action) afterPivot(ctx *actions.ActionContext, n nodes.Node, infra *Infra, capiClustersNamespace string, h operatorHandover) error {
	if !a.moveManagement && !a.clusterConfig.Spec.GitOpsEnabled {
		ctx.Status.Start("Moving the keos cluster operator 🗝️")
		defer ctx.Status.End(false)

		if err := a.handOverToWorkloadOperator(n, capiClustersNamespace, h); err != nil {
			return err
		}
		ctx.Status.End(true) // End Moving the keos cluster operator
		stepDone("operator-handover")
	}

	ctx.Status.Start("Executing post-install steps 🎖️")
	defer ctx.Status.End(false)

	if err := infra.postInstallPhase(n, kubeconfigPath); err != nil {
		return err
	}
	ctx.Status.End(true)
	stepDone("post-install")
	return nil
}

type operatorHandover struct {
	provider      Provider
	privateParams PrivateParams
	keosRegistry  KeosRegistry
	helmRegistry  HelmRegistry
	roleARN       string
}

// handOverToWorkloadOperator moves the ClusterConfig and KeosCluster to the workload cluster. Each one is copied only
// while it is still in the bootstrap, so a resume after a partial handover skips what already moved.
func (a *action) handOverToWorkloadOperator(n nodes.Node, capiClustersNamespace string, h operatorHandover) error {
	// Wait for keoscluster-controller-manager deployment to be ready
	c := "kubectl --kubeconfig " + kubeconfigPath + " rollout status deploy keoscluster-controller-manager -n kube-system --timeout=5m"
	_, err := commons.ExecuteCommand(n, c, 5, 3)
	if err != nil {
		return errors.Wrap(err, "failed to wait for keoscluster controller ready")
	}

	if a.clusterConfig != nil && bootstrapHas(n, capiClustersNamespace, "clusterconfig", a.clusterConfig.Metadata.Name) {
		c = "kubectl -n " + capiClustersNamespace + " patch clusterconfig " + a.clusterConfig.Metadata.Name + " -p '{\"metadata\":{\"ownerReferences\":null,\"finalizers\":null}}' --type=merge"
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to remove clusterconfig ownerReferences and finalizers")
		}

		// Move clusterConfig to workload cluster
		c = "kubectl -n " + capiClustersNamespace + " get clusterconfig " + a.clusterConfig.Metadata.Name + " -o json | kubectl apply --kubeconfig " + kubeconfigPath + " -f-"
		_, err = commons.ExecuteCommand(n, copyIfAbsentIn(kubeconfigPath, capiClustersNamespace, "clusterconfig", a.clusterConfig.Metadata.Name, c), 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to move clusterconfig to workload cluster")
		}

		// Delete clusterconfig in management cluster
		c = "kubectl -n " + capiClustersNamespace + " delete clusterconfig " + a.clusterConfig.Metadata.Name
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to delete clusterconfig in management cluster")
		}
	}

	if bootstrapHas(n, capiClustersNamespace, "keoscluster", a.keosCluster.Metadata.Name) {
		// Move keoscluster to workload cluster
		c = "kubectl -n " + capiClustersNamespace + " get keoscluster " + a.keosCluster.Metadata.Name + " -o json | jq 'del(.status)' | kubectl apply --kubeconfig " + kubeconfigPath + " -f-"
		_, err = commons.ExecuteCommand(n, copyIfAbsentIn(kubeconfigPath, capiClustersNamespace, "keoscluster", a.keosCluster.Metadata.Name, c), 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to move keoscluster to workload cluster")
		}

		c = "kubectl -n " + capiClustersNamespace + " patch keoscluster " + a.keosCluster.Metadata.Name + " -p '{\"metadata\":{\"finalizers\":null}}' --type=merge"
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to scale keoscluster deployment to 1")
		}

		// Delete keoscluster in management cluster
		c = "kubectl -n " + capiClustersNamespace + " delete keoscluster " + a.keosCluster.Metadata.Name
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "failed to delete keoscluster in management cluster")
		}
	}

	err = h.provider.deployClusterOperator(n, h.privateParams, a.clusterCredentials, h.keosRegistry, a.clusterConfig, "", false, h.helmRegistry)
	if err != nil {
		return errors.Wrap(err, "failed to deploy cluster operator")
	}

	// [EKS] Patch AWSManagedControlPlane to use identityRef AWSClusterRoleIdentity
	if h.roleARN != "" {
		// check awsmanagedcontrolplane exists if not wait till it exists
		c = "kubectl --kubeconfig " + kubeconfigPath + " -n cluster-" + a.keosCluster.Metadata.Name + " get awsmanagedcontrolplane " + a.keosCluster.Metadata.Name + "-control-plane"
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			// wait for awsmanagedcontrolplane to be created
			c = "kubectl --kubeconfig " + kubeconfigPath + " -n cluster-" + a.keosCluster.Metadata.Name + " wait --for=condition=Available --timeout=5m awsmanagedcontrolplane " + a.keosCluster.Metadata.Name + "-control-plane"
			_, err = commons.ExecuteCommand(n, c, 5, 3)
			if err != nil {
				return errors.Wrap(err, "failed to wait for awsmanagedcontrolplane to be created")
			}
		}
		// patch awsmanagedcontrolplane to use identityRef AWSClusterRoleIdentity with name "<cluster-name>-role-identity"
		c = "kubectl --kubeconfig " + kubeconfigPath + " -n cluster-" + a.keosCluster.Metadata.Name + " patch awsmanagedcontrolplane " + a.keosCluster.Metadata.Name + "-control-plane --type='merge' -p '{\"spec\": {\"identityRef\": {\"kind\": \"AWSClusterRoleIdentity\", \"name\": \"" + a.keosCluster.Metadata.Name + "-role-identity\"}}}'"
		_, err = commons.ExecuteCommand(n, c, 5, 3)
		if err != nil {
			return errors.Wrap(err, "Failed to patch AWSManagedControlPlane to use identityRef AWSClusterRoleIdentity")
		}
	}
	return nil
}
