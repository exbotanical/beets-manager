from typing import Annotated

from cyclopts import Parameter

type Flag = Annotated[bool, Parameter(negative=())]
type Excludes = Annotated[
    tuple[str, ...], Parameter(name=["--exclude", "-e"], negative=())
]
type SkipCheck = Annotated[bool, Parameter(name=["--skip-check", "-s"], negative=())]
