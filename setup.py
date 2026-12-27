"""Build only the SDK and the core modules it actually imports."""

from setuptools import setup
from setuptools.command.build_py import build_py


class SdkModules(build_py):
    def find_package_modules(self, package, package_dir):
        allowed = {
            "app": {"__init__", "config"},
            "app.guardrails": {"__init__", "capacity", "evaluator", "manifest", "prevention", "rules"},
            "app.models": {"__init__", "event", "incident", "incident_memory", "prediction"},
            "app.services": {"__init__", "adaptive_retrieval", "ai_provider", "redaction"},
        }.get(package)
        modules = super().find_package_modules(package, package_dir)
        return modules if allowed is None else [item for item in modules if item[1] in allowed]


setup(cmdclass={"build_py": SdkModules})
