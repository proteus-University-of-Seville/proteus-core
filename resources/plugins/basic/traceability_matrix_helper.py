# ==========================================================================
# File: traceability_matrix_helper.py
# Description: Traceability matrix helper functions and classes
# Date: 07/02/2024
# Version: 0.1
# Author: José María Delgado Sánchez
# ==========================================================================

# --------------------------------------------------------------------------
# Standard library imports
# --------------------------------------------------------------------------

import logging
from typing import List

# --------------------------------------------------------------------------
# Third-party library imports
# --------------------------------------------------------------------------

from lxml import etree as ET

# --------------------------------------------------------------------------
# Plugin imports
# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# Proteus imports
# --------------------------------------------------------------------------

from proteus.model import (
    ProteusID,
    PROTEUS_CODE,
    PROTEUS_NAME,
)
from proteus.model.object import Object
from proteus.model.properties.code_property import ProteusCode
from proteus.views.components.abstract_component import ProteusComponent


# Module configuration
log = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# Function: class_group
# --------------------------------------------------------------------------
def class_group(object_classes: List[str], class_list: List[str]) -> int:
    """
    Position, in the given list of classes, of the first class that the object
    has. Objects are grouped by it in the rows and columns of a traceability
    matrix.

    :param object_classes: Classes of the object.
    :param class_list: Classes of the matrix, in the order they must be shown.
    :return: The position of the class, or the length of the list if none.
    """
    for position, class_tag in enumerate(class_list):
        if class_tag in object_classes:
            return position
    return len(class_list)


# --------------------------------------------------------------------------
# Class: TraceabilityMatrixHelper
# Description: This class provides helper functions to work with the
#              traceability matrix.
# Date: 07/02/2024
# Version: 0.1
# Author: José María Delgado Sánchez
# --------------------------------------------------------------------------
# TODO: Add cache capabilities to avoid innecesary calls to the controller
# when there is no objects changes.
class TraceabilityMatrixHelper(ProteusComponent):
    """
    Provides helper functions to work with the traceability matrix.

    The class provides two methods to be used in the traceability
    matrix XSLT file. The first one gets the objects from a list of classes
    and the second one checks if a trace of one of the given types exists
    between two objects.
    """

    # --------------------------------------------------------------------------
    # Method: get_objects_from_classes
    # Description: This method (XSLT function) recieves a string with space-separated
    #              Proteus classes and return a node-set (List[_Element]) with the
    #              objects information that have the specified classes.
    # Date: 08/02/2024
    # Version: 0.2
    # Author: José María Delgado Sánchez
    # --------------------------------------------------------------------------
    def get_objects_from_classes(self, context, classes: str) -> List[ET._Element]:
        """
        This method (XSLT function) recieves a string with space-separated
        Proteus classes and return a node-set (List[_Element]) with the objects
        information that have the specified classes.

        The selected object information is parsed in an specific XML format
        to make easier XSLT processing and improve readability.

        The object information retrieved is the Id, the label (the Code, or
        the name if proteus code is not found) and the name, which templates
        can show e.g. as the tooltip of the label.

        The objects are grouped by class, in the order of the given classes
        (an object belongs to the first of them that it has), and sorted by
        label inside each group.

        The XML format is the following:
            <object id="1234">
                <label>Object label</label>
                <name>Object name</name>
            </object>

        :param context: The XSLT context (need to be present in the function signature)
        :param classes: A string with space-separated Proteus classes

        :return: A node-set (XPath object) with the objects information
        """
        classes = classes[0]

        # Objects -------------------------------------------------------------
        # Get the objects from the classes present in the project
        class_list: List[str] = classes.strip().split()
        objects: List[Object] = self._controller.get_objects(class_list)

        # Create ObjectMatrixInformation from objects and sort them by label
        objects_information: List[ObjectMatrixInformation] = []
        for obj in objects:
            name_prop = obj.get_property(PROTEUS_NAME)
            obj_name: str = name_prop.value if name_prop is not None else ""

            # Try to get the proteus code, if not found, use the name
            obj_label: str
            code_prop = obj.get_property(PROTEUS_CODE)
            if code_prop is not None:
                code: ProteusCode = code_prop.value
                obj_label = code.to_string()
            else:
                obj_label = obj_name

            # Create the object information item and add it to the list
            objects_information.append(
                ObjectMatrixInformation(
                    obj.id, obj_label, obj_name, class_group(obj.classes, class_list)
                )
            )

        # Sort the objects by the position of their class in the list of
        # classes and, inside each class, by label
        objects_information.sort(key=lambda obj: (obj.group, obj.label))

        # Node-set ------------------------------------------------------------
        node_set: List[ET._Element] = []

        # Add the object information to the root element
        for obj_info in objects_information:
            node = obj_info.generate_node()
            node_set.append(node)

        return node_set

    # --------------------------------------------------------------------------
    # Method: check_trace
    # Description: This method (XSLT function) checks if a trace of one of the
    #              given types exists between two objects.
    # Date: 08/02/2024
    # Version: 0.2
    # Author: José María Delgado Sánchez
    #         Amador Durán Toro (generalized from a single hardcoded
    #         dependency trace type to a caller-provided list of types)
    # --------------------------------------------------------------------------
    def check_trace(
        self, context, source_id: ProteusID, target_id: ProteusID, trace_types: List[str]
    ) -> str:
        """
        This method (XSLT function) checks if a trace of one of the given
        types exists from the source object to the target object.

        :param context: The XSLT context (no need to be present in the function signature)
        :param source_id: The id of the source object
        :param target_id: The id of the target object
        :param trace_types: The trace types to consider, space-separated if
            passed as a single string (as XSLT does for a text node)

        :return: True if such a trace exists, False otherwise. The result is
                 returned as string to be used in the XSLT file.
        """
        source_id = source_id[0]
        target_id = target_id[0]

        # XSLT passes a single-string list for a text node; split it into
        # individual trace type names
        if len(trace_types) == 1:
            trace_types = trace_types[0].split()

        # Get the source and target objects
        try:
            source_obj: Object = self._controller.get_element(source_id)
            self._controller.get_element(
                target_id
            )  # Check existence

        # If an error occurs, return False
        except Exception as e:
            log.error(f"Error while trying to get the source and target objects: {e}")
            return str(False)

        # Get source traces
        source_traces = source_obj.get_traces()
        for trace in source_traces:
            # Check if the trace is one of the requested types
            if trace.traceType in trace_types:
                # Check if the target object is the target of the trace
                if target_id in trace.value:
                    return str(True)

        return str(False)


# --------------------------------------------------------------------------
# Class: ObjectMatrixInformation
# Description: This class represents the information of an object in the
#              traceability matrix.
# Date: 07/02/2024
# Version: 0.1
# Author: José María Delgado Sánchez
# --------------------------------------------------------------------------
class ObjectMatrixInformation:
    """
    Class that represents the basic information of an object in the
    traceability matrix. It generates the node (etree.Element) with the
    object information in a specific XML format to make easier XSLT
    processing.

    The object information retrieved is the Id, the matrix label and the
    name of the object.
    """

    def __init__(self, id: ProteusID, label: str, name: str = "", group: int = 0):
        self.id = id
        self.label = label
        self.name = name
        # Position of the class of the object in the list of classes of the
        # matrix, which is the order in which the classes are shown
        self.group = group

    def generate_node(self) -> ET._Element:
        """
        Get the XML representation of the object information
        """
        element = ET.Element("object", id=self.id)
        label = ET.SubElement(element, "label")
        label.text = self.label
        name = ET.SubElement(element, "name")
        name.text = self.name
        return element
