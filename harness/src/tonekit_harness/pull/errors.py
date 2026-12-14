"""What a pull raises: nothing it could not finish is left half-written."""


class PullError(RuntimeError):
    """The bucket could not be listed or read, or what came back is not what a pull takes."""
