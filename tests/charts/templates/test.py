import base64
import logging
import sys
import unittest

import yaml

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


def load_template(yaml_file):
    try:
        with open(yaml_file) as file:
            documents = yaml.safe_load_all(file)
            list_of_documents = [doc for doc in documents]
            return list_of_documents
    except yaml.YAMLError as error:
        print("Error in configuration file: ", error)


class ChartTemplateTests(unittest.TestCase):
    def test_set_affinity(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-node-chrome',
            f'{RELEASE_NAME}selenium-distributor',
            f'{RELEASE_NAME}selenium-node-edge',
            f'{RELEASE_NAME}selenium-node-firefox',
            f'{RELEASE_NAME}selenium-event-bus',
            f'{RELEASE_NAME}selenium-router',
            f'{RELEASE_NAME}selenium-session-map',
            f'{RELEASE_NAME}selenium-session-queue',
        ]
        count = 0
        logger.info(f"Assert affinity is set in global and nodes")
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert affinity is set in resource {doc['metadata']['name']}")
                self.assertTrue(
                    doc['spec']['template']['spec']['affinity']['podAffinity'][
                        'requiredDuringSchedulingIgnoredDuringExecution'
                    ][0]['labelSelector']['matchExpressions']
                    is not None
                )
                count += 1
        self.assertEqual(count, len(resources_name), "Not all resources have affinity set")

    def test_ingress_traefik_annotations(self):
        resources_name = [f'{RELEASE_NAME}selenium-ingress']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Ingress':
                logger.info(f"Assert ingress ingress annotations")
                logger.info(f"Config `ingress.traefik.entryPoints` can be overwritten by custom `ingress.annotations`")
                self.assertTrue(
                    doc['metadata']['annotations']['traefik.ingress.kubernetes.io/router.entrypoints']
                    == 'web,websecure'
                )
                logger.info(f"Custom middleware annotation can be set via `ingress.annotations`")
                self.assertTrue(
                    doc['metadata']['annotations']['traefik.ingress.kubernetes.io/router.middlewares']
                    == 'selenium-default-chain@kubernetescrd'
                )
                logger.info(f"Default router TLS annotation is disabled by setting `ingress.traefik.tls.enabled=false`")
                self.assertTrue(doc['metadata']['annotations'].get('traefik.ingress.kubernetes.io/router.tls') is None)
                logger.info(f"Service-level Traefik annotations are handled on backend Service, not Ingress")
                self.assertTrue(
                    doc['metadata']['annotations'].get('traefik.ingress.kubernetes.io/service.serversscheme') is None
                )
                self.assertTrue(
                    doc['metadata']['annotations'].get('traefik.ingress.kubernetes.io/service.serverstransport') is None
                )
                logger.info(f"Config `ingress.traefik.pathMatcher` sets router path matcher annotation")
                self.assertTrue(
                    doc['metadata']['annotations']['traefik.ingress.kubernetes.io/router.pathmatcher'] == 'PathPrefix'
                )
                count += 1
        self.assertEqual(count, len(resources_name), "No ingress resources found")

    def test_ingress_traefik_servers_transport(self):
        ingress_name = f'{RELEASE_NAME}selenium-ingress'
        servers_transport_name = f'{ingress_name}-serverstransport'
        service_names = [f'{RELEASE_NAME}selenium-router', f'{RELEASE_NAME}selenium-hub']
        namespace = "default"
        ingress_found = False
        backend_service_found = False
        servers_transport_found = False
        for doc in LIST_OF_DOCUMENTS:
            if doc['kind'] == 'Ingress' and doc['metadata']['name'] == ingress_name:
                logger.info(f"Assert ingress does not carry backend Service annotations")
                self.assertTrue(
                    doc['metadata']['annotations'].get('traefik.ingress.kubernetes.io/service.serverstransport') is None
                )
                self.assertTrue(
                    doc['metadata']['annotations'].get('traefik.ingress.kubernetes.io/service.serversscheme') is None
                )
                ingress_found = True
            if doc['kind'] == 'Service' and doc['metadata']['name'] in service_names:
                logger.info(f"Assert backend Service has Traefik transport annotations")
                expected_ref = f'{namespace}-{servers_transport_name}@kubernetescrd'
                service_annotations = doc['metadata'].get('annotations', {})
                self.assertEqual(
                    service_annotations['traefik.ingress.kubernetes.io/service.serversscheme'],
                    'https',
                )
                self.assertEqual(
                    service_annotations['traefik.ingress.kubernetes.io/service.serverstransport'],
                    expected_ref,
                )
                backend_service_found = True
            if doc['kind'] == 'ServersTransport' and doc['metadata']['name'] == servers_transport_name:
                logger.info(f"Assert Traefik ServersTransport forwarding timeouts are set")
                self.assertFalse(doc['spec']['insecureSkipVerify'])
                forwarding_timeouts = doc['spec']['forwardingTimeouts']
                self.assertEqual(forwarding_timeouts['dialTimeout'], '30s')
                self.assertEqual(forwarding_timeouts['responseHeaderTimeout'], '360s')
                self.assertEqual(forwarding_timeouts['idleConnTimeout'], '360s')
                servers_transport_found = True
        self.assertTrue(ingress_found, "No ingress resource found")
        self.assertTrue(backend_service_found, "No backend service found with Traefik transport annotations")
        self.assertTrue(servers_transport_found, "No Traefik ServersTransport resource found")

    def test_sub_path_append_to_node_grid_url_and_basic_auth_should_not_include(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-secrets',
        ]
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Secret':
                logger.info(f"Assert graphql url is constructed without basic auth in url")
                base64_url = doc['data']['SE_NODE_GRID_URL']
                decoded_url = base64.b64decode(base64_url).decode('utf-8')
                self.assertTrue(decoded_url == 'https://10.10.10.10:8443/selenium', decoded_url)

    def test_sub_path_set_to_grid_env_var(self):
        resources_name = [f'{RELEASE_NAME}selenium-router']
        is_present = False
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert subPath is set to Router env SE_SUB_PATH")
                list_env = doc['spec']['template']['spec']['containers'][0]['env']
                for env in list_env:
                    if env['name'] == 'SE_SUB_PATH' and env['value'] == '/selenium':
                        is_present = True
        self.assertTrue(is_present, "ENV variable SE_SUB_PATH is not populated")

    def test_graphql_url_for_autoscaling_constructed_without_basic_auth_in_url(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-secrets',
        ]
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Secret':
                logger.info(f"Assert graphql url is constructed without basic auth in url")
                base64_url = doc['data']['SE_NODE_GRID_GRAPHQL_URL']
                decoded_url = base64.b64decode(base64_url).decode('utf-8')
                self.assertTrue(
                    decoded_url == f'https://{RELEASE_NAME}selenium-router.default:4444/selenium/graphql', decoded_url
                )

    def test_distributor_new_session_thread_pool_size(self):
        resources_name = [f'{RELEASE_NAME}selenium-distributor']
        is_present = False
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(
                    f"Assert newSessionThreadPoolSize is set to Distributor env SE_NEW_SESSION_THREAD_POOL_SIZE"
                )
                list_env = doc['spec']['template']['spec']['containers'][0]['env']
                for env in list_env:
                    if env['name'] == 'SE_NEW_SESSION_THREAD_POOL_SIZE' and env['value'] == '24':
                        is_present = True
        self.assertTrue(is_present, "ENV variable SE_NEW_SESSION_THREAD_POOL_SIZE is not populated")

    def test_disable_ui_set_to_grid_env_var(self):
        resources_name = [f'{RELEASE_NAME}selenium-router']
        is_present = False
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert option disable UI is set to Router env SE_DISABLE_UI")
                list_env = doc['spec']['template']['spec']['containers'][0]['env']
                for env in list_env:
                    if env['name'] == 'SE_DISABLE_UI' and env['value'] == 'true':
                        is_present = True
        self.assertTrue(is_present, "ENV variable SE_DISABLE_UI is not populated")

    def test_log_level_set_to_logging_config_map(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-node-chrome',
            f'{RELEASE_NAME}selenium-distributor',
            f'{RELEASE_NAME}selenium-node-edge',
            f'{RELEASE_NAME}selenium-node-firefox',
            f'{RELEASE_NAME}selenium-event-bus',
            f'{RELEASE_NAME}selenium-router',
            f'{RELEASE_NAME}selenium-session-map',
            f'{RELEASE_NAME}selenium-session-queue',
        ]
        logger.info(f"Assert log level value is set to logging ConfigMap")
        count_config = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] == f'{RELEASE_NAME}selenium-logging-config' and doc['kind'] == 'ConfigMap':
                self.assertTrue(doc['data']['SE_LOG_LEVEL'] == 'FINE')
                count_config += 1
        self.assertEqual(count_config, 1, "No logging ConfigMap found")
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                is_present = False
                logger.info(f"Assert logging ConfigMap is set to envFrom in resource {doc['metadata']['name']}")
                list_env_from = doc['spec']['template']['spec']['containers'][0]['envFrom']
                for env in list_env_from:
                    if env.get('configMapRef') is not None:
                        if env['configMapRef']['name'] == f'{RELEASE_NAME}selenium-logging-config':
                            is_present = True
                self.assertTrue(is_present, "envFrom doesn't contain logging ConfigMap")
                count += 1
        self.assertEqual(count, len(resources_name), "Logging ConfigMap is not present in expected resources")

    def test_node_port_set_when_service_type_is_node_port(self):
        single_node_port = {
            f'{RELEASE_NAME}selenium-distributor': 30553,
            f'{RELEASE_NAME}selenium-router': 30444,
            f'{RELEASE_NAME}selenium-session-queue': 30559,
        }
        count = 0
        logger.info(f"Assert NodePort is set to components service")
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in single_node_port.keys() and doc['kind'] == 'Service':
                logger.info(f"Assert NodePort is set to service {doc['metadata']['name']}")
                self.assertTrue(
                    doc['spec']['ports'][0]['nodePort'] == single_node_port[doc['metadata']['name']],
                    f"Service {doc['metadata']['name']} with expect NodePort {single_node_port[doc['metadata']['name']]} is not found",
                )
                count += 1
        self.assertEqual(count, len(single_node_port.keys()), "Number of services with NodePort is not correct")

    def test_all_metadata_name_is_prefixed_with_release_name(self):
        logger.info(f"Assert all metadata name is prefixed with RELEASE NAME")
        prefix = "selenium-" if RELEASE_NAME == "" else RELEASE_NAME
        for doc in LIST_OF_DOCUMENTS:
            logger.info(f"Assert metadata name: {doc['metadata']['name']}")
            self.assertTrue(
                doc['metadata']['name'].startswith(RELEASE_NAME),
                f"Metadata name {doc['metadata']['name']} is not prefixed with RELEASE NAME: {RELEASE_NAME}",
            )

    def test_extra_script_import_to_node_configmap(self):
        resources_name = [f'{RELEASE_NAME}selenium-node-config']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'ConfigMap':
                logger.info(f"Assert default file is imported to Node ConfigMap")
                self.assertTrue(doc['data']['nodeProbe.sh'] != "")
                self.assertTrue(doc['data']['nodePreStop.sh'] != "")
                self.assertTrue(doc['data']['nodeCustomTask.sh'] != "")
                self.assertTrue(doc['data']['setFromCommand.sh'] != "")
                count += 1
        self.assertEqual(count, len(resources_name), "No node config resources found")

    def test_extra_script_import_to_uploader_configmap(self):
        resources_name = [f'{RELEASE_NAME}selenium-uploader-config']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'ConfigMap':
                logger.info(f"Assert extra script is imported to Uploader ConfigMap")
                self.assertTrue(doc['data']['upload.sh'] is not None)
                self.assertTrue(doc['data']['setFromCommand.sh'] is not None)
                count += 1
        self.assertEqual(count, len(resources_name), "No uploader config resources found")

    def test_extra_script_import_to_recorder_configmap(self):
        resources_name = [f'{RELEASE_NAME}selenium-recorder-config']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'ConfigMap':
                logger.info(f"Assert extra script is imported to Recorder ConfigMap")
                self.assertTrue(doc['data']['video.sh'] is not None)
                self.assertTrue(doc['data']['setFromCommand.sh'] is not None)
                count += 1
        self.assertEqual(count, len(resources_name), "No recorder config resources found")

    def test_upload_conf_mount_to_video_container(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-node-chrome',
            f'{RELEASE_NAME}selenium-node-edge',
            f'{RELEASE_NAME}selenium-node-firefox',
        ]
        is_present = False
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert upload config is mounted to the container")
                video_container = None
                uploader_container = None
                for container in doc['spec']['template']['spec']['containers']:
                    if container['name'] == 'video':
                        video_container = container
                    if container['name'] == 's3':
                        uploader_container = container
                # Test for case override upload config in Edge node
                if doc['metadata']['name'] == f'{RELEASE_NAME}selenium-node-edge':
                    self.assertTrue(uploader_container is None, "Video uploader should be disabled in Edge node config")
                    continue
                list_volume_mounts = None
                if uploader_container is not None:
                    list_volume_mounts = uploader_container['volumeMounts']
                else:
                    list_volume_mounts = video_container['volumeMounts']
                for volume in list_volume_mounts:
                    if volume['mountPath'] == '/opt/selenium/upload.conf':
                        is_present = True
        self.assertTrue(is_present, "Volume mount for upload config is not present in the container")

    def test_terminationGracePeriodSeconds_in_deployment_autoscaling(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-node-chrome',
        ]
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert terminationGracePeriodSeconds is set in resource {doc['metadata']['name']}")
                self.assertTrue(doc['spec']['template']['spec']['terminationGracePeriodSeconds'] == 7200)
                count += 1
        self.assertEqual(
            count,
            len(resources_name),
            "node.terminationGracePeriodSeconds doesn't override a higher value than autoscaling.terminationGracePeriodSeconds",
        )

        resources_name = [
            f'{RELEASE_NAME}selenium-node-edge',
            f'{RELEASE_NAME}selenium-node-firefox',
        ]
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert terminationGracePeriodSeconds is set in resource {doc['metadata']['name']}")
                self.assertTrue(doc['spec']['template']['spec']['terminationGracePeriodSeconds'] == 3600)
                count += 1
        self.assertEqual(
            count,
            len(resources_name),
            "node.terminationGracePeriodSeconds doesn't inherit the global value autoscaling.terminationGracePeriodSeconds",
        )

    def test_enable_leftovers_cleanup(self):
        resources_name = [f'{RELEASE_NAME}selenium-node-config']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'ConfigMap':
                logger.info(f"Assert ENV vars for function leftovers cleanup is set to Node ConfigMap")
                self.assertEqual(doc['data']['SE_ENABLE_BROWSER_LEFTOVERS_CLEANUP'], 'true')
                self.assertEqual(doc['data']['SE_BROWSER_LEFTOVERS_INTERVAL_SECS'], '3600')
                self.assertEqual(doc['data']['SE_BROWSER_LEFTOVERS_PROCESSES_SECS'], '7200')
                self.assertEqual(doc['data']['SE_BROWSER_LEFTOVERS_TEMPFILES_DAYS'], '1')
                count += 1
        self.assertEqual(count, len(resources_name), "No node config resources found")

    def test_enable_tracing(self):
        resources_name = [f'{RELEASE_NAME}selenium-logging-config']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'ConfigMap':
                logger.info(f"Assert ENV vars for Tracing disabled is set to Node ConfigMap")
                self.assertEqual(doc['data']['SE_ENABLE_TRACING'], 'false')
                count += 1
        self.assertEqual(count, len(resources_name), "No node config resources found")

    def test_update_strategy_in_all_components(self):
        recreate = [
            f'{RELEASE_NAME}selenium-distributor',
            f'{RELEASE_NAME}selenium-event-bus',
            f'{RELEASE_NAME}selenium-router',
            f'{RELEASE_NAME}selenium-session-map',
            f'{RELEASE_NAME}selenium-session-queue',
            f'{RELEASE_NAME}selenium-node-chrome',
            f'{RELEASE_NAME}selenium-node-edge',
            f'{RELEASE_NAME}selenium-node-firefox',
        ]
        rolling = []
        count_recreate = 0
        count_rolling = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in rolling and doc['kind'] == 'Deployment':
                logger.info(f"Assert updateStrategy is set in resource {doc['metadata']['name']}")
                self.assertTrue(
                    doc['spec']['strategy']['type'] == 'RollingUpdate',
                    f"Resource {doc['metadata']['name']} doesn't have strategy RollingUpdate",
                )
                count_rolling += 1
            if doc['metadata']['name'] in recreate and doc['kind'] == 'Deployment':
                logger.info(f"Assert updateStrategy is set in resource {doc['metadata']['name']}")
                self.assertTrue(
                    doc['spec']['strategy']['type'] == 'Recreate',
                    f"Resource {doc['metadata']['name']} doesn't have strategy Recreate",
                )
                count_recreate += 1
        self.assertEqual(count_rolling, len(rolling), "No deployment resources found with strategy RollingUpdate")
        self.assertEqual(count_recreate, len(recreate), "No deployment resources found with strategy Recreate")

    def test_topologySpreadConstraints_in_all_components(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-node-chrome',
            f'{RELEASE_NAME}selenium-node-edge',
            f'{RELEASE_NAME}selenium-node-firefox',
            f'{RELEASE_NAME}selenium-distributor',
            f'{RELEASE_NAME}selenium-event-bus',
            f'{RELEASE_NAME}selenium-router',
            f'{RELEASE_NAME}selenium-session-map',
            f'{RELEASE_NAME}selenium-session-queue',
        ]
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert topologySpreadConstraints is set in resource {doc['metadata']['name']}")
                self.assertTrue(
                    doc['spec']['template']['spec']['topologySpreadConstraints'][0]['labelSelector']['matchLabels'][
                        'app'
                    ]
                    == doc['metadata']['name']
                )
                count += 1
        self.assertEqual(count, len(resources_name), "No deployment resources found with topologySpreadConstraints")

    def test_scheduler_name_set_only_where_configured(self):
        nodes = {
            f'{RELEASE_NAME}selenium-node-chrome': 'custom-scheduler',
            f'{RELEASE_NAME}selenium-node-firefox': None,
        }
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in nodes and doc['kind'] == 'Deployment':
                logger.info(f"Assert schedulerName in resource {doc['metadata']['name']}")
                self.assertEqual(doc['spec']['template']['spec'].get('schedulerName'), nodes[doc['metadata']['name']])
                count += 1
        self.assertEqual(count, len(nodes), "Not all node deployments found")

    def test_not_create_basic_auth_secret_when_nameOverride_is_set(self):
        resources_name = [f'{RELEASE_NAME}selenium-basic-auth-secrets']
        count = 0
        logger.info(f"Assert basic auth secret is not created when nameOverride is set")
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Secret':
                count += 1
        self.assertEqual(count, 0, "Basic auth secret resource is created when nameOverride is set")

    def test_router_envFrom_secretRef_name_use_external_secret_when_basicAuth_nameOverride_is_set(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-node-chrome',
            f'{RELEASE_NAME}selenium-node-edge',
            f'{RELEASE_NAME}selenium-node-firefox',
            f'{RELEASE_NAME}selenium-distributor',
            f'{RELEASE_NAME}selenium-event-bus',
            f'{RELEASE_NAME}selenium-router',
            f'{RELEASE_NAME}selenium-session-map',
            f'{RELEASE_NAME}selenium-session-queue',
        ]
        is_present = False
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(
                    f"Assert envFrom secretRef name is set to external secret when basicAuth nameOverride is set"
                )
                list_env_from = doc['spec']['template']['spec']['containers'][0]['envFrom']
                for env in list_env_from:
                    if env.get('secretRef') is not None:
                        if env['secretRef']['name'] == 'my-external-basic-auth-secret':
                            is_present = True
        self.assertTrue(is_present, "ENV variable from secretRef name is not set to external secret")

    def test_scaler_triggers_auth_wiring(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-node-chrome',
            f'{RELEASE_NAME}selenium-node-edge',
            f'{RELEASE_NAME}selenium-node-firefox',
        ]
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'ScaledObject':
                trigger = doc['spec']['triggers'][0]
                if trigger['type'] == 'external':
                    logger.info(f"Assert external scaler trigger has scalerAddress and no authenticationRef")
                    self.assertIn(
                        'scalerAddress',
                        trigger['metadata'],
                        'scalerAddress must be set for the external scaler trigger',
                    )
                    self.assertNotIn(
                        'authenticationRef', trigger, 'authenticationRef must not be set in external scaler mode'
                    )
                else:
                    logger.info(f"Assert authenticationRef name is added to selenium-grid scaler triggers")
                    self.assertTrue(trigger['authenticationRef']['name'], f'{RELEASE_NAME}selenium-scaler-trigger-auth')

    def test_scaler_triggers_parameter_nodeMaxSessions_global_and_individual_value(self):
        resources_name = {
            f'{RELEASE_NAME}selenium-node-chrome': 2,
            f'{RELEASE_NAME}selenium-node-edge': 3,
            f'{RELEASE_NAME}selenium-node-firefox': 1,
        }
        count = 0
        for resource_name in resources_name.keys():
            for doc in LIST_OF_DOCUMENTS:
                if doc['metadata']['name'] == resource_name and doc['kind'] == 'ScaledObject':
                    logger.info(f"Assert nodeMaxSessions parameter is set in scaler triggers")
                    self.assertTrue(
                        str(doc['spec']['triggers'][0]['metadata']['nodeMaxSessions'])
                        == str(resources_name[doc['metadata']['name']])
                    )
                if doc['metadata']['name'] == resource_name and doc['kind'] == 'Deployment':
                    for env in doc['spec']['template']['spec']['containers'][0]['env']:
                        if env['name'] == 'SE_NODE_MAX_SESSIONS':
                            self.assertTrue(
                                env['value'] == str(resources_name[doc['metadata']['name']]), "Value is not matched"
                            )
                        if env['name'] == 'SE_NODE_PLATFORM_NAME':
                            self.assertTrue(env['value'] == "", "Platform name is not matched")
                        if env['name'] == 'SE_NODE_BROWSER_VERSION':
                            self.assertTrue(env['value'] == "", "Browser version is not matched")
                            count += 1
        self.assertEqual(
            count, len(resources_name.keys()), f"Expected {len(resources_name.keys())} resources but found {count}"
        )

    def test_monitoring_service_monitor(self):
        resource_name = f'{RELEASE_NAME}selenium-metrics-exporter'
        found = False
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] == resource_name and doc['kind'] == 'ServiceMonitor':
                logger.info(f"Assert ServiceMonitor selects Hub/Router and scrapes tcp-metrics port")
                selector = doc['spec']['selector']['matchLabels']
                self.assertIn('app', selector, "ServiceMonitor selector missing app label")
                endpoints = doc['spec']['endpoints']
                self.assertEqual(len(endpoints), 1)
                self.assertEqual(endpoints[0]['port'], 'tcp-metrics')
                self.assertEqual(endpoints[0]['path'], '/metrics')
                found = True
        self.assertTrue(found, "No ServiceMonitor found")

    def test_monitoring_grafana_dashboards(self):
        expected_dashboards = [
            'selenium-cross-browser',
            'selenium-grid-overview',
            'selenium-node-health',
            'selenium-queue-capacity',
            'selenium-sessions',
        ]
        expected_names = {f'{RELEASE_NAME}{d}' for d in expected_dashboards}
        found_names = set()
        for doc in LIST_OF_DOCUMENTS:
            if doc['kind'] == 'ConfigMap' and doc['metadata'].get('labels', {}).get('grafana_dashboard') == '1':
                name = doc['metadata']['name']
                found_names.add(name)
                logger.info(f"Found Grafana dashboard ConfigMap: {name}")
                self.assertIn(name, expected_names, f"Unexpected dashboard ConfigMap: {name}")
                self.assertTrue(doc['data'], "Dashboard ConfigMap has no data")
        self.assertEqual(found_names, expected_names, f"Dashboard ConfigMaps mismatch: found {found_names}")

    def test_monitoring_metrics_port(self):
        # dummy.yaml uses isolateComponents=true so the entry point is the Router service
        resources_name = [f'{RELEASE_NAME}selenium-router']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Service':
                logger.info(f"Assert tcp-metrics port is exposed on router service when monitoring is enabled")
                ports = doc['spec']['ports']
                metrics_ports = [p for p in ports if p.get('name') == 'tcp-metrics']
                self.assertEqual(len(metrics_ports), 1, "tcp-metrics port not found on router service")
                self.assertEqual(metrics_ports[0]['port'], 9615)
                count += 1
        self.assertEqual(count, len(resources_name), "No router service found")

    def test_monitoring_metrics_container_port(self):
        # The router Deployment must render a single container `ports` list that keeps the
        # tcp-metrics port. A duplicate `ports` block silently drops it once applied (issue #3152).
        resources_name = [f'{RELEASE_NAME}selenium-router']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert tcp-metrics container port is exposed on router deployment")
                container = doc['spec']['template']['spec']['containers'][0]
                ports = container['ports']
                metrics_ports = [p for p in ports if p.get('name') == 'tcp-metrics']
                self.assertEqual(len(metrics_ports), 1, "tcp-metrics container port not found on router deployment")
                self.assertEqual(metrics_ports[0]['containerPort'], 9615)
                count += 1
        self.assertEqual(count, len(resources_name), "No router deployment found")

    def test_extra_volumes_and_init_containers_in_router_and_distributor(self):
        resources_name = [f'{RELEASE_NAME}selenium-router', f'{RELEASE_NAME}selenium-distributor']
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(
                    f"Assert extraVolumes, extraVolumeMounts and initContainers are set in {doc['metadata']['name']}"
                )
                pod_spec = doc['spec']['template']['spec']
                self.assertIn('fetch-agent', [c['name'] for c in pod_spec['initContainers']])
                self.assertIn('agent', [v['name'] for v in pod_spec['volumes']])
                self.assertIn('/agent', [m['mountPath'] for m in pod_spec['containers'][0]['volumeMounts']])
                count += 1
        self.assertEqual(count, len(resources_name), "No router or distributor deployment found")

    def test_http_route_default_rule_targets_router(self):
        routes = [doc for doc in LIST_OF_DOCUMENTS if doc and doc['kind'] == 'HTTPRoute']
        self.assertEqual(len(routes), 1, "Expected exactly one HTTPRoute")
        route = routes[0]
        logger.info(f"Assert HTTPRoute {route['metadata']['name']} attaches to the Gateway and routes to the Router")
        self.assertEqual(route['metadata']['name'], f'{RELEASE_NAME}selenium-httproute')
        spec = route['spec']
        self.assertEqual(spec['parentRefs'][0]['name'], 'my-gateway')
        self.assertEqual(spec['hostnames'], ['grid.my.domain.com'])
        rule = spec['rules'][0]
        self.assertEqual(rule['matches'][0]['path'], {'type': 'PathPrefix', 'value': '/selenium'})
        self.assertEqual(rule['backendRefs'], [{'name': f'{RELEASE_NAME}selenium-router', 'port': 4444}])
        self.assertEqual(rule['timeouts'], {'request': '3600s', 'backendRequest': '3600s'})

    def test_probes_in_event_bus_session_map_and_session_queue(self):
        resources_name = [
            f'{RELEASE_NAME}selenium-event-bus',
            f'{RELEASE_NAME}selenium-session-map',
            f'{RELEASE_NAME}selenium-session-queue',
        ]
        count = 0
        for doc in LIST_OF_DOCUMENTS:
            if doc['metadata']['name'] in resources_name and doc['kind'] == 'Deployment':
                logger.info(f"Assert startup, readiness and liveness probes are set in {doc['metadata']['name']}")
                container = doc['spec']['template']['spec']['containers'][0]
                port = container['ports'][0]['containerPort']
                for probe in ['startupProbe', 'readinessProbe', 'livenessProbe']:
                    self.assertEqual(container[probe]['httpGet']['path'], '/readyz')
                    self.assertEqual(container[probe]['httpGet']['port'], port)
                count += 1
        self.assertEqual(count, len(resources_name), "No event bus, session map or session queue Deployments found")


if __name__ == '__main__':
    failed = False
    try:
        FILE_NAME = sys.argv[1]
        RELEASE_NAME = sys.argv[2]
        if RELEASE_NAME == "selenium":
            RELEASE_NAME = ""
        else:
            RELEASE_NAME = RELEASE_NAME + "-"
        LIST_OF_DOCUMENTS = load_template(FILE_NAME)
        suite = unittest.TestLoader().loadTestsFromTestCase(ChartTemplateTests)
        test_runner = unittest.TextTestRunner(verbosity=3)
        failed = not test_runner.run(suite).wasSuccessful()
    except Exception as e:
        logger.fatal(e)
        failed = True

    if failed:
        exit(1)
