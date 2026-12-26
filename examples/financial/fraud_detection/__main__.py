"""Entry point: ``python -m examples.financial.fraud_detection``."""

import asyncio

from examples.financial.fraud_detection.fraud_detection_example import FraudDetectionExample

if __name__ == "__main__":
    asyncio.run(FraudDetectionExample.main())
