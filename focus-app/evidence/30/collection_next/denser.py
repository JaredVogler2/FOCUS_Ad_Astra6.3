"""Double both lifetime workloads on the same CS722 study, with the same memory cap."""

from dataclasses import replace

from . import compare

if __name__ == "__main__":
    compare.CASE = replace(compare.CASE, baseline_tasks=256, rework_tasks=160)
    compare.main()
