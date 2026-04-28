from importlib import import_module


__all__ = ["TeacherService", "ImageResource", "ImageResourceService"]


def __getattr__(name: str):
    if name == "TeacherService":
        return import_module(f"{__name__}.teacher_service").TeacherService
    if name == "ImageResource":
        return import_module(f"{__name__}.image_resource_service").ImageResource
    if name == "ImageResourceService":
        return import_module(f"{__name__}.image_resource_service").ImageResourceService
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
