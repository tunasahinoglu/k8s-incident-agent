"""Kubernetes API clients authenticated with scoped ServiceAccounts.

During local dev, the local kubeconfig has cluster-admin permissions. To make sure RBAC
is really enforced (not just written in YAML), we mint short-lived tokens for the
read-only and executor ServiceAccounts via the TokenRequest API.
"""

import os
import time

from kubernetes import client, config
from kubernetes.client.rest import ApiException

from agent.config import get_settings

TOKEN_TTL_SECONDS = 600
CACHE_TTL_SECONDS = 300

_client_cache: dict[str, tuple[float, client.ApiClient]] = {}


def _base_configuration() -> client.Configuration:
    cfg = client.Configuration()
    if os.environ.get("KUBERNETES_SERVICE_HOST"):
        config.load_incluster_config(client_configuration=cfg)
    else:
        config.load_kube_config(context=get_settings().kube_context, client_configuration=cfg)
    return cfg


def _mint_sa_token(base_cfg: client.Configuration, sa_name: str, namespace: str) -> str:
    core = client.CoreV1Api(client.ApiClient(base_cfg))
    body = client.AuthenticationV1TokenRequest(
        spec=client.V1TokenRequestSpec(expiration_seconds=TOKEN_TTL_SECONDS)
    )
    try:
        response = core.create_namespaced_service_account_token(sa_name, namespace, body)
    except ApiException as exc:
        if exc.status == 404:
            raise RuntimeError(f"ServiceAccount {namespace}/{sa_name} not found. Run: make rbac") from exc
        raise
    return response.status.token


def scoped_api_client(sa_name: str) -> client.ApiClient:
    """Return an ApiClient authenticated as the given ServiceAccount in TARGET_NAMESPACE."""
    settings = get_settings()
    if not settings.use_scoped_rbac:
        return client.ApiClient(_base_configuration())

    now = time.monotonic()
    cached = _client_cache.get(sa_name)
    if cached and cached[0] > now:
        return cached[1]

    base_cfg = _base_configuration()
    token = _mint_sa_token(base_cfg, sa_name, settings.target_namespace)

    # Copy only cluster host and TLS verification; drop any admin client certificates.
    scoped = client.Configuration()
    scoped.host = base_cfg.host
    scoped.ssl_ca_cert = base_cfg.ssl_ca_cert
    scoped.verify_ssl = base_cfg.verify_ssl
    scoped.api_key = {"authorization": f"Bearer {token}"}

    api_client = client.ApiClient(scoped)
    _client_cache[sa_name] = (now + CACHE_TTL_SECONDS, api_client)
    return api_client


def reader_clients() -> tuple[client.CoreV1Api, client.AppsV1Api, client.CustomObjectsApi]:
    api = scoped_api_client(get_settings().reader_service_account)
    return client.CoreV1Api(api), client.AppsV1Api(api), client.CustomObjectsApi(api)


def executor_clients() -> tuple[client.CoreV1Api, client.AppsV1Api]:
    api = scoped_api_client(get_settings().executor_service_account)
    return client.CoreV1Api(api), client.AppsV1Api(api)


def clear_client_cache() -> None:
    _client_cache.clear()
