"""The CartoStore Datasets that the `network` tests read, named once. When CartoStore redeploys one under a new
id, change it here (look the new id up with `cartoagent datasets search kidney` or `cartoagent datasets
collections`), then run the network tests: CARTOAGENT_NETWORK_TESTS=1 make test.

    from helpers.live import MULTISAMPLE, MULTISAMPLE_IGAN, BULL2024
"""

# Xenium human kidney, IgA nephropathy vs a healthy donor: a Multi-sample dataset with the Samples igan and
# nondiseased
MULTISAMPLE = "xenium-human-kidney-igan-healthy-multisample-20260913"
MULTISAMPLE_IGAN = f"{MULTISAMPLE}-igan"
MULTISAMPLE_NONDISEASED = f"{MULTISAMPLE}-nondiseased"
# Xenium human kidney, IgA nephropathy (Bull lab, 2024): one Dataset
BULL2024 = "xenium-human-kidney-igan-bull2024-20260516"
