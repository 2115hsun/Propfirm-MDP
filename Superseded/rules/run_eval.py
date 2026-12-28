"""Run script.

TODO: run the eval study from a config and save the results.

    python -m pfa.run_eval configs/eval_lucid25k.json
"""


def load_config(config_path):
    # TODO: read the JSON config
    raise NotImplementedError


def main(config_path):
    # TODO: load rules, policy, costs and data
    # TODO: build the entry sources (strategy, placebo, open)
    # TODO: replay each source under both same-bar readings
    # TODO: pass rates, bootstrap intervals, strategy minus placebo
    # TODO: zero-edge theory from pfa/mdp.py; EV per eval
    # TODO: save summary.json, attempts.parquet, trades.parquet, manifest.json to results/eval/<run id>/
    raise NotImplementedError


if __name__ == "__main__":
    # TODO: call main with the config path from the command line
    pass
