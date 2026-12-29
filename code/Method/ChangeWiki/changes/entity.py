from enum import Enum


class MstGranularity(Enum):
    FILE = "File"
    CLASS = "Class"
    FUNCTION = "Function"
    FUNCTION_INTERNAL = "Function_Internal"


class Entity:

    def __init__(self, data: dict):
        self.entity_id = data["entityId"]
        self.entity_granularity = data["entityGranularity"]
        self.entity_name = data["entityName"]
        self.file_name = data["fileName"]
        self.parent_id = data["parentId"]
        self.internal_group_id = data["internalGroupId"]
        self.node_string_info = data["nodeStringInfo"]
        self.parameters = data["parameters"]
        self.before_begin_line = data["beforeBeginLine"]
        self.after_begin_line = data["afterBeginLine"]
        self.before_end_line = data["beforeEndLine"]
        self.after_end_line = data["afterEndLine"]
        self.local_name = data["localName"]
        self.entity_true_granularity = data["entityTrueGranularity"]
        self.simple_node_string_info = self._add_simple_string_info()

    @classmethod
    def from_attributes(cls,
                        entity_id: str,
                        entity_name: str,
                        file_name: str,
                        entity_granularity: str = "",
                        parent_id: str = "",
                        internal_group_id: str = "",
                        node_string_info: str = "",
                        parameters: list = None,
                        before_begin_line: int = 0,
                        after_begin_line: int = 0,
                        before_end_line: int = 0,
                        after_end_line: int = 0,
                        local_name: str = ""):

        if parameters is None:
            parameters = []

        data = {
            "entityId": entity_id,
            "entityGranularity": entity_granularity,
            "entityName": entity_name,
            "fileName": file_name,
            "parentId": parent_id,
            "internalGroupId": internal_group_id,
            "nodeStringInfo": node_string_info,
            "parameters": parameters,
            "beforeBeginLine": before_begin_line,
            "afterBeginLine": after_begin_line,
            "beforeEndLine": before_end_line,
            "afterEndLine": after_end_line,
            "localName": local_name
        }

        return cls(data)

    @classmethod
    def from_minimal_info(cls, entity_name: str, file_name: str):
        return cls.from_attributes(
            entity_id=f"auto_{entity_name}",
            entity_name=entity_name,
            file_name=file_name,
            entity_granularity="function"
        )

    def __hash__(self):
        return hash((self.entity_id, self.entity_name))

    def __repr__(self):
        return self.entity_granularity + " " + self.entity_name + " " + self.file_name

    def _add_simple_string_info(self):
        return self.file_name + "-" + self.entity_name + "-" + self.entity_granularity
