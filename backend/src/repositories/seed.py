from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert


def insert_if_missing(connection, table, values: dict, natural_key: str) -> None:
    if connection.dialect.name == "postgresql":
        statement = pg_insert(table).values(**values).on_conflict_do_nothing(index_elements=[natural_key])
    else:
        base = mysql_insert(table).values(**values)
        statement = base.on_duplicate_key_update(**{natural_key: table.c[natural_key]})
    connection.execute(statement)


def upsert_by_unique(connection, table, values: dict, unique_column: str) -> None:
    """按唯一列插入或整行更新（blocked 卷重新放行、卷重入库时复用凭据行）。"""
    dialect = connection.dialect.name
    if dialect == "postgresql":
        statement = pg_insert(table).values(**values).on_conflict_do_update(
            index_elements=[unique_column], set_=values,
        )
    elif dialect == "mysql":
        statement = mysql_insert(table).values(**values).on_duplicate_key_update(**values)
    else:
        # SQLite 及测试方言
        existing = connection.execute(
            table.select().where(table.c[unique_column] == values[unique_column])
        ).mappings().first()
        statement = (
            table.update().where(table.c[unique_column] == values[unique_column]).values(**values)
            if existing is not None else table.insert().values(**values)
        )
    connection.execute(statement)
