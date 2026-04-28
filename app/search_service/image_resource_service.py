from __future__ import annotations

import os
from dataclasses import dataclass

from app.config import config


@dataclass
class ImageResource:
    index: int
    name: str
    relative_path: str
    absolute_path: str
    url: str


class ImageResourceService:
    def __init__(self):
        self._resources: list[ImageResource] = []

    def refresh_catalog(self) -> list[ImageResource]:
        resources: list[ImageResource] = []
        index = 1

        for root, _, files in os.walk(config.STATIC_DIR):
            for file_name in sorted(files):
                if not file_name.lower().endswith(config.IMAGE_EXTENSIONS):
                    continue

                absolute_path = os.path.join(root, file_name)
                relative_path = os.path.relpath(absolute_path, config.STATIC_DIR).replace("\\", "/")
                resources.append(
                    ImageResource(
                        index=index,
                        name=file_name,
                        relative_path=relative_path,
                        absolute_path=absolute_path,
                        url=config.static_url(relative_path),
                    )
                )
                index += 1

        self._resources = resources
        self._write_catalog(resources)
        return resources

    def get_resources(self) -> list[ImageResource]:
        if not self._resources:
            return self.refresh_catalog()
        return self._resources

    def list_resources_text(self) -> str:
        resources = self.get_resources()
        if not resources:
            return "No image resources are currently available."

        lines = [
            "Available image resources. Prefer using the numeric id when sending images.",
        ]
        for resource in resources:
            lines.append(f"{resource.index}. {resource.name}")
        return "\n".join(lines)

    def resolve(self, image_id_or_name: str) -> ImageResource | None:
        resources = self.get_resources()
        query = image_id_or_name.strip()
        if not query:
            return None

        if query.isdigit():
            target_index = int(query)
            for resource in resources:
                if resource.index == target_index:
                    return resource

        lowered = query.lower()
        exact_matches = [item for item in resources if item.name.lower() == lowered]
        if exact_matches:
            return exact_matches[0]

        partial_matches = [item for item in resources if lowered in item.name.lower()]
        if partial_matches:
            return partial_matches[0]

        return None

    def _write_catalog(self, resources: list[ImageResource]) -> None:
        lines = [f"{item.index}|{item.name}|{item.relative_path}|{item.url}" for item in resources]
        with open(config.IMAGE_CATALOG_PATH, "w", encoding="utf-8") as file:
            file.write("\n".join(lines))
