"""API method table: maps editor calls to CAM bridge functions.

No Fusion imports here. ``make_dispatch`` takes the bridge module and a
main-thread caller, so tests can pass fakes.
"""

from .server import MethodNotFound

# method name -> bridge function name. Every one of these runs on Fusion's
# main thread.
BRIDGE_METHODS = {
    "status": "status",
    "listSetupTypes": "list_setup_types",
    "listSetups": "list_setups",
    "listStrategies": "list_strategies",
    "strategyParameters": "strategy_parameters",
    "setupParameters": "setup_parameters",
    "listOperations": "list_operations",
    "operationParameters": "operation_parameters",
    "selectedOperationParameters": "selected_operation_parameters",
}


def make_dispatch(call_on_main, bridge):
    """Return dispatch(method, params) for BlocksServer.

    call_on_main(fn, **kwargs) runs fn on Fusion's main thread and returns its
    result (or raises).
    """

    def dispatch(method, params):
        if method == "ping":
            return {"pong": True}
        fn_name = BRIDGE_METHODS.get(method)
        if fn_name is None:
            raise MethodNotFound(method)
        fn = getattr(bridge, fn_name)
        return call_on_main(fn, **params)

    return dispatch
