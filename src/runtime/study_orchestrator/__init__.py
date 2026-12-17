# -*- coding: utf-8 -*-
"""Eris Study Orchestrator — Shared Blackboard + Fast/Medium/Slow Learning Loops."""
from .blackboard import StudyBlackboard
from .conductor import StudyConductor
from .doc_ingestor import DocAnchor, IngestedDocument, ingest_document
from .synthesizer import MultiSourceSynthesizer, SourceItem, fetch_source, split_raw_sources
from .visual_splitter import VisualSplitResult, split_visual_blocks
from .worker_pipeline import StudyWorkerPipeline

__all__ = [
    "DocAnchor",
    "IngestedDocument",
    "MultiSourceSynthesizer",
    "SourceItem",
    "StudyBlackboard",
    "StudyConductor",
    "StudyWorkerPipeline",
    "VisualSplitResult",
    "fetch_source",
    "ingest_document",
    "split_raw_sources",
    "split_visual_blocks",
]
