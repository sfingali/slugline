"""Optional synthetic timing check. Run from the project root."""
import json
from pathlib import Path
import sys
import timeit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mm_next.editor import EditorController
from mm_next.model import Block, Document, ElementType
from mm_next.pagination import paginate
from mm_next.room import Room
from mm_next.split import edit_split
from mm_next.web_server import serialize_state


def main():
    blocks = []
    for i in range(100):
        heading = Block(ElementType.SCENE)
        heading.text = f"INT. STATION {i} - DAY"
        blocks.append(heading)
        for _ in range(10):
            b = Block(ElementType.ACTION)
            b.text = "A kettle boils. Jo looks out at the empty street. A late bus rounds the bend."
            blocks.append(b)
    ctrl = EditorController(Document(blocks=blocks))
    edit_split(ctrl, "script", 0)
    room = Room(ctrl)
    room.state("A", "Jo", "")
    print(len(ctrl.doc.blocks), "blocks,", ctrl.layout.page_count, "pages")
    for label, fn, n in [
        ("Pagination", lambda: paginate(ctrl.doc), 10),
        ("Editor state and JSON", lambda: json.dumps(serialize_state(ctrl)), 3),
        ("Idle room and JSON", lambda: json.dumps(room.state("A", "Jo", "", "0")), 5000),
    ]:
        best = min(timeit.repeat(fn, number=n, repeat=3))
        print(label, round(best * 1000 / n, 4), "ms")


if __name__ == "__main__":
    main()
