#!/usr/bin/env python
"""Run the same minimal experiment for several explicit seeds."""
import argparse
import copy
import json

import minimal_experiment


def main(arguments=None):
    minimal_experiment.utf8_console()
    parser = argparse.ArgumentParser(description="用多种子重复 minimal_experiment.py 的同一流程",
                                     parents=[minimal_experiment.build_parser()], add_help=False)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    args = parser.parse_args(arguments)
    results = []
    for seed in args.seeds:
        current = copy.deepcopy(args)
        current.seed = seed
        current.name = args.name + "-seed-" + str(seed)
        results.append(run := minimal_experiment.run_experiment(current))
        run["seed"] = seed
    print(json.dumps({"runs": results}, ensure_ascii=False))


if __name__ == "__main__":
    main()
