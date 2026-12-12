"""为文本记忆写回队列补齐重试状态字段。"""

from typing import cast

from sqlalchemy import Table, inspect

from src.common.database.database_model import TextMemoryWriteback
from .models import MigrationExecutionContext


def migrate_v63_to_v64(context: MigrationExecutionContext) -> None:
    """让队列表结构与当前 ORM 模型一致，并兼容已存在的队列数据。"""

    connection = context.connection
    table = cast(Table, inspect(TextMemoryWriteback).local_table)
    table.create(connection, checkfirst=True)

    existing_columns = {
        column["name"] for column in inspect(connection).get_columns("text_memory_writebacks")
    }
    if "attempts" not in existing_columns:
        connection.exec_driver_sql(
            "ALTER TABLE text_memory_writebacks ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0"
        )
    if "retry_at" not in existing_columns:
        connection.exec_driver_sql(
            "ALTER TABLE text_memory_writebacks ADD COLUMN retry_at FLOAT NOT NULL DEFAULT 0"
        )
    if "checkpoint" not in existing_columns:
        connection.exec_driver_sql(
            "ALTER TABLE text_memory_writebacks ADD COLUMN checkpoint VARCHAR"
        )
