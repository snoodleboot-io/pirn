"""Entry point: ``python -m examples.financial.loan_underwriting``."""

import asyncio

from examples.financial.loan_underwriting.loan_underwriting_example import LoanUnderwritingExample

if __name__ == "__main__":
    asyncio.run(LoanUnderwritingExample.main())
