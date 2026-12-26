"""Entry point: ``python -m examples.software_execution.ci_pipeline``."""

import asyncio

from examples.software_execution.ci_pipeline.ci_pipeline_example import CiPipelineExample

if __name__ == "__main__":
    asyncio.run(CiPipelineExample.main())
