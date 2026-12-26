"""Entry point: ``python -m examples.lab_batch.lab_batch``."""

import asyncio

from examples.lab_batch.lab_batch.lab_batch_example import LabBatchExample

if __name__ == "__main__":
    asyncio.run(LabBatchExample.main())
