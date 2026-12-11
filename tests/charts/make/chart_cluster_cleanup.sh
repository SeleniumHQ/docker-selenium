#!/bin/bash

echo "Set ENV variables"
CLUSTER=${CLUSTER:-"minikube"}
CLUSTER_NAME=${CLUSTER_NAME:-"chart-testing"}

cleanup() {
  if [ "${CLUSTER}" = "kind" ]; then
    echo "Clean up Kind cluster"
    kind delete clusters ${CLUSTER_NAME}
  elif [ "${CLUSTER}" = "minikube" ]; then
    echo "Clean up Minikube cluster"
    # Explicit env instead of `sudo -E`, which sudo-rs (Ubuntu 26.04) ignores.
    sudo -S env "HOME=$HOME" CHANGE_MINIKUBE_NONE_USER=true minikube delete
  fi
}

cleanup
