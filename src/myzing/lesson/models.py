"""Versioned lesson files. Keep format-specific author fields when round-tripping JSON."""

from __future__ import annotations

from dataclasses import dataclass

from . import LessonError


def _fields(data: dict) -> dict:
    fields = dict(data)
    version = fields.pop("version", 1)  # files written before versioning are version 1
    if type(version) is not int or version != 1:
        raise LessonError("version must be 1")
    return fields


@dataclass
class LessonPlan:
    sources: list[dict]
    intent: dict  # Concept ladder or skit premise, along with the author's evidence notes.
    version: int = 1

    @classmethod
    def from_dict(cls, data: dict) -> LessonPlan:
        fields = _fields(data)
        return cls(sources=fields.pop("sources"), intent=fields)

    def to_dict(self) -> dict:
        return {**self.intent, "version": self.version, "sources": self.sources}


@dataclass
class LessonScript:
    topic: str
    stage: str
    beats: list[dict]
    settings: dict
    version: int = 1

    @classmethod
    def from_dict(cls, data: dict) -> LessonScript:
        fields = _fields(data)
        return cls(
            topic=fields.pop("topic"), stage=fields.pop("stage"), beats=fields.pop("beats"), settings=fields
        )

    def to_dict(self) -> dict:
        return {
            **self.settings,
            "version": self.version,
            "topic": self.topic,
            "stage": self.stage,
            "beats": self.beats,
        }
