"""API method table: maps editor calls to local logic or CAM bridge functions.

No Fusion imports here. ``make_dispatch`` takes the bridge module, a
main-thread caller and a library, so tests can pass fakes.

- LOCAL methods are pure Python (ownership, compile, library files) and run on
  the server thread.
- BRIDGE methods touch Fusion and run on Fusion's main thread.
"""

from . import addons, compiler, model
from .server import MethodNotFound

# method name -> bridge function name (run on Fusion's main thread)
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
    # Milestone 2
    "strategiesForType": "strategies_for_type",
    "strategyParametersForType": "strategy_parameters_for_type",
    "setupTypeParameters": "setup_type_parameters",
    "listToolLibraries": "list_tool_libraries",
    "listTools": "list_tools",
    # Milestone 3
    "captureOperation": "capture_operation",
    "captureSelectedOperation": "capture_selected_operation",
    "captureSetup": "capture_setup",
}

APPLY_TIMEOUT_S = 600


def make_dispatch(call_on_main, bridge, library=None):
    """Return dispatch(method, params) for BlocksServer.

    call_on_main(fn, _timeout=None, **kwargs) runs fn on Fusion's main thread
    and returns its result (or raises).
    """

    resolver = library.resolve if library is not None else None

    def apply_template(template, setup_index=None, generate=False):
        compiled = compiler.compile_template(template, resolver)
        if not compiled["ok"]:
            return {"ok": False, "errors": compiled["errors"], "report": None}
        report = call_on_main(bridge.apply_plan, _timeout=APPLY_TIMEOUT_S,
                              plan=compiled["plan"], setup_index=setup_index,
                              generate=generate)
        return {"ok": report.get("failed") is None, "errors": [], "report": report,
                "plan": compiled["plan"]}

    def need_library():
        if library is None:
            raise MethodNotFound("library")
        return library

    local = {
        "ping": lambda: {"pong": True},
        "catalog": addons.catalog,
        "newTemplate": lambda name="Untitled", setup_type=model.DEFAULT_SETUP_TYPE:
            model.new_template(name, setup_type),
        "normalize": lambda template: model.normalize(template, resolver),
        "compile": lambda template: compiler.compile_template(template, resolver),
        "applyTemplate": apply_template,
        "libraryInfo": lambda: need_library().info(),
        "listTemplates": lambda: need_library().list_templates(),
        "loadTemplate": lambda id, version=None: need_library().load(id, version),
        "saveTemplate": lambda template: need_library().save(template),
    }

    def dispatch(method, params):
        if method in local:
            return local[method](**params)
        fn_name = BRIDGE_METHODS.get(method)
        if fn_name is None:
            raise MethodNotFound(method)
        return call_on_main(getattr(bridge, fn_name), **params)

    return dispatch
