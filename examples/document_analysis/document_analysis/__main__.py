"""Entry point: ``python -m examples.document_analysis.document_analysis``."""

import asyncio

from examples.document_analysis.document_analysis.document_analysis_example import (
    DocumentAnalysisExample,
)

if __name__ == "__main__":
    asyncio.run(DocumentAnalysisExample.main())
