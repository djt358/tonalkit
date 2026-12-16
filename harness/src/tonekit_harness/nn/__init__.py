"""The neural tone model's offline pipeline (R141): `tkh nn export` (per-syllable features from
tonalkit's own analysis), `tkh nn train` (a numpy `tone-cnn-v1`, weights as safetensors) and
`tkh nn eval` (the trained weights, run by the Rust forward pass, against the fitted templates)."""
