"""
executors/android/ui_parser.py
==============================
Parses uiautomator XML dumps, filters out non-interactive elements,
and returns a highly compressed representation to save context tokens.
"""

import xml.etree.ElementTree as ET
import re

def parse_xml_to_compact_list(xml_path: str) -> list:
    """Parses Android layout XML into list of interactable nodes."""
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
    except Exception as e:
        print(f"[UIParser] Failed to parse XML: {e}")
        return []

    interactables = []

    def recurse(node):
        text = node.attrib.get("text", "").strip()
        resource_id = node.attrib.get("resource-id", "").strip()
        clickable = node.attrib.get("clickable", "false").lower() == "true"
        content_desc = node.attrib.get("content-desc", "").strip()
        bounds = node.attrib.get("bounds", "").strip()
        class_name = node.attrib.get("class", "").strip()

        # We keep nodes that are clickable, text fields, or have descriptions/IDs
        is_relevant = clickable or text or content_desc or (resource_id and "id/" in resource_id)
        
        if is_relevant and bounds:
            interactables.append({
                "text": text,
                "resource_id": resource_id,
                "content_desc": content_desc,
                "class": class_name,
                "clickable": clickable,
                "bounds": bounds
            })

        for child in node:
            recurse(child)

    recurse(root)
    return interactables

def get_center_coords(bounds_str: str) -> tuple:
    """Parses bounds '[x1,y1][x2,y2]' to return (center_x, center_y)."""
    m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds_str)
    if not m:
        return (0, 0)
    x1, y1, x2, y2 = map(int, m.groups())
    cx = (x1 + x2) // 2
    cy = (y1 + y2) // 2
    return (cx, cy)

def format_compact_list_for_llm(interactables: list) -> str:
    """Formats elements as lines of simplified text to feed Epsilon."""
    lines = []
    for idx, node in enumerate(interactables):
        desc = f"Index {idx}: "
        props = []
        if node["text"]:
            props.append(f"text='{node['text']}'")
        if node["resource_id"]:
            props.append(f"id='{node['resource_id'].split('/')[-1]}'")
        if node["content_desc"]:
            props.append(f"desc='{node['content_desc']}'")
        if node["class"]:
            props.append(f"class='{node['class'].split('.')[-1]}'")
        props.append(f"bounds={node['bounds']}")
        
        desc += ", ".join(props)
        lines.append(desc)
        
    return "\n".join(lines)
