# Mirrors beets 2.14.1 beets/library/queries.py for what beets-manager uses; beets
# annotates the sort as dbcore.sort.Sort, a module that beets.dbcore does not
# import, which type checkers read as unknown.

from beets.dbcore.query import Query
from beets.dbcore.sort import Sort
from beets.library import LibModel

def parse_query_string(s: str, model_cls: type[LibModel]) -> tuple[Query, Sort]: ...
