from agent.tools.argocd import argocd_app_history
from agent.tools.k8s import (
    describe_pod,
    get_deployment,
    get_events,
    get_pod_logs,
    list_pods,
    rollout_history,
)
from agent.tools.prometheus import query_prometheus
from agent.tools.rag import search_past_incidents, search_runbooks

INVESTIGATION_TOOLS = [
    list_pods,
    describe_pod,
    get_pod_logs,
    get_events,
    get_deployment,
    rollout_history,
    query_prometheus,
    argocd_app_history,
    search_runbooks,
    search_past_incidents,
]
