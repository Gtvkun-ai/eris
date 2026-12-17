# -*- coding: utf-8 -*-
"""Eris Study Orchestrator — Shared Blackboard + Fast/Medium/Slow Learning Loops."""
from .blackboard import StudyBlackboard
from .conductor import StudyConductor
from .doc_ingestor import DocAnchor, IngestedDocument, ingest_document
from .worker_pipeline import StudyWorkerPipeline

__all__ = [
    "DocAnchor",
    "IngestedDocument",
    "StudyBlackboard",
    "StudyConductor",
    "StudyWorkerPipeline",
    "ingest_document",
]
