"""
Google Slides MCP Tools

This module provides MCP tools for interacting with Google Slides API.

IMPORTANT NOTES FOR TEXT INSERTION:
- You CANNOT insert text directly into a slide (page) object
- You MUST first create a text box shape, then insert text into that shape
- Use create_slide_text_box() to create a text box with text in one operation
- Or use batch_update_presentation() with createShape + insertText requests

Common Object ID Errors:
- "Object could not be found": The object ID doesn't exist
- "Object does not allow text editing": The object is a slide/image/non-text shape
"""

import logging
import asyncio
import uuid
from typing import List, Dict, Any, Optional


from auth.service_decorator import require_google_service
from core.server import server
from core.utils import handle_http_errors
from core.comments import create_comment_tools

logger = logging.getLogger(__name__)


def _generate_object_id() -> str:
    """Generate a unique object ID for new elements."""
    return f"TextBox_{uuid.uuid4().hex[:12]}"


def _create_text_box_requests(
    slide_id: str,
    text: str,
    x: float = 100,
    y: float = 100,
    width: float = 400,
    height: float = 100,
    object_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Create batch requests to add a text box with text to a slide.
    
    Args:
        slide_id: The object ID of the slide (page) to add the text box to
        text: The text content to insert
        x: X position in points (from left)
        y: Y position in points (from top)
        width: Width of the text box in points
        height: Height of the text box in points
        object_id: Optional custom object ID for the text box
        
    Returns:
        List of batch update requests
    """
    if object_id is None:
        object_id = _generate_object_id()
    
    requests = [
        # First, create the text box shape
        {
            "createShape": {
                "objectId": object_id,
                "shapeType": "TEXT_BOX",
                "elementProperties": {
                    "pageObjectId": slide_id,
                    "size": {
                        "width": {"magnitude": width, "unit": "PT"},
                        "height": {"magnitude": height, "unit": "PT"},
                    },
                    "transform": {
                        "scaleX": 1,
                        "scaleY": 1,
                        "translateX": x,
                        "translateY": y,
                        "unit": "PT",
                    },
                },
            }
        },
        # Then, insert text into the text box
        {
            "insertText": {
                "objectId": object_id,
                "insertionIndex": 0,
                "text": text,
            }
        },
    ]
    
    return requests


@server.tool()
@handle_http_errors("create_presentation", service_type="slides")
@require_google_service("slides", "slides")
async def create_presentation(
    service, user_google_email: str, title: str = "Untitled Presentation"
) -> str:
    """
    Create a new Google Slides presentation.

    Args:
        user_google_email (str): The user's Google email address. Required.
        title (str): The title for the new presentation. Defaults to "Untitled Presentation".

    Returns:
        str: Details about the created presentation including ID and URL.
    """
    logger.info(
        f"[create_presentation] Invoked. Email: '{user_google_email}', Title: '{title}'"
    )

    body = {"title": title}

    result = await asyncio.to_thread(service.presentations().create(body=body).execute)

    presentation_id = result.get("presentationId")
    presentation_url = f"https://docs.google.com/presentation/d/{presentation_id}/edit"

    confirmation_message = f"""Presentation Created Successfully for {user_google_email}:
- Title: {title}
- Presentation ID: {presentation_id}
- URL: {presentation_url}
- Slides: {len(result.get("slides", []))} slide(s) created"""

    logger.info(f"Presentation created successfully for {user_google_email}")
    return confirmation_message


@server.tool()
@handle_http_errors("get_presentation", is_read_only=True, service_type="slides")
@require_google_service("slides", "slides_read")
async def get_presentation(
    service, user_google_email: str, presentation_id: str
) -> str:
    """
    Get details about a Google Slides presentation.

    Args:
        user_google_email (str): The user's Google email address. Required.
        presentation_id (str): The ID of the presentation to retrieve.

    Returns:
        str: Details about the presentation including title, slides count, and metadata.
    """
    logger.info(
        f"[get_presentation] Invoked. Email: '{user_google_email}', ID: '{presentation_id}'"
    )

    result = await asyncio.to_thread(
        service.presentations().get(presentationId=presentation_id).execute
    )

    title = result.get("title", "Untitled")
    slides = result.get("slides", [])
    page_size = result.get("pageSize", {})

    slides_info = []
    for i, slide in enumerate(slides, 1):
        slide_id = slide.get("objectId", "Unknown")
        page_elements = slide.get("pageElements", [])

        # Collect text from the slide whose JSON structure is very complicated
        # https://googleapis.github.io/google-api-python-client/docs/dyn/slides_v1.presentations.html#get
        slide_text = ""
        try:
            texts_from_elements = []
            for page_element in slide.get("pageElements", []):
                shape = page_element.get("shape", None)
                if shape and shape.get("text", None):
                    text = shape.get("text", None)
                    if text:
                        text_elements_in_shape = []
                        for text_element in text.get("textElements", []):
                            text_run = text_element.get("textRun", None)
                            if text_run:
                                content = text_run.get("content", None)
                                if content:
                                    start_index = text_element.get("startIndex", 0)
                                    text_elements_in_shape.append(
                                        (start_index, content)
                                    )

                        if text_elements_in_shape:
                            # Sort text elements within a single shape
                            text_elements_in_shape.sort(key=lambda item: item[0])
                            full_text_from_shape = "".join(
                                [item[1] for item in text_elements_in_shape]
                            )
                            texts_from_elements.append(full_text_from_shape)

            # cleanup text we collected
            slide_text = "\n".join(texts_from_elements)
            slide_text_rows = slide_text.split("\n")
            slide_text_rows = [row for row in slide_text_rows if len(row.strip()) > 0]
            if slide_text_rows:
                slide_text_rows = ["    > " + row for row in slide_text_rows]
                slide_text = "\n" + "\n".join(slide_text_rows)
            else:
                slide_text = ""
        except Exception as e:
            logger.warning(f"Failed to extract text from the slide {slide_id}: {e}")
            slide_text = f"<failed to extract text: {type(e)}, {e}>"

        slides_info.append(
            f"  Slide {i}: ID {slide_id}, {len(page_elements)} element(s), text: {slide_text if slide_text else 'empty'}"
        )

    confirmation_message = f"""Presentation Details for {user_google_email}:
- Title: {title}
- Presentation ID: {presentation_id}
- URL: https://docs.google.com/presentation/d/{presentation_id}/edit
- Total Slides: {len(slides)}
- Page Size: {page_size.get("width", {}).get("magnitude", "Unknown")} x {page_size.get("height", {}).get("magnitude", "Unknown")} {page_size.get("width", {}).get("unit", "")}

Slides Breakdown:
{chr(10).join(slides_info) if slides_info else "  No slides found"}"""

    logger.info(f"Presentation retrieved successfully for {user_google_email}")
    return confirmation_message


@server.tool()
@handle_http_errors("batch_update_presentation", service_type="slides")
@require_google_service("slides", "slides")
async def batch_update_presentation(
    service,
    user_google_email: str,
    presentation_id: str,
    requests: List[Dict[str, Any]],
) -> str:
    """
    Apply batch updates to a Google Slides presentation.
    
    IMPORTANT: When inserting text, you CANNOT insert text directly into a slide.
    You must first create a TEXT_BOX shape, then insert text into that shape.
    
    Common Error: "The object (X) does not allow text editing"
    This means you're trying to insert text into a slide or non-text object.
    
    Correct approach for inserting text:
    1. First create a shape: {"createShape": {"objectId": "myTextBox1", 
       "shapeType": "TEXT_BOX", "elementProperties": {...}}}
    2. Then insert text: {"insertText": {"objectId": "myTextBox1", 
       "insertionIndex": 0, "text": "Hello"}}
    
    TIP: Use create_slide_text_box() or add_slide_with_text() for easier text insertion.

    Args:
        user_google_email (str): The user's Google email address. Required.
        presentation_id (str): The ID of the presentation to update.
        requests (List[Dict[str, Any]]): List of update requests to apply.

    Returns:
        str: Details about the batch update operation results.
    """
    logger.info(
        f"[batch_update_presentation] Invoked. Email: '{user_google_email}', ID: '{presentation_id}', Requests: {len(requests)}"
    )

    body = {"requests": requests}

    result = await asyncio.to_thread(
        service.presentations()
        .batchUpdate(presentationId=presentation_id, body=body)
        .execute
    )

    replies = result.get("replies", [])

    confirmation_message = f"""Batch Update Completed for {user_google_email}:
- Presentation ID: {presentation_id}
- URL: https://docs.google.com/presentation/d/{presentation_id}/edit
- Requests Applied: {len(requests)}
- Replies Received: {len(replies)}"""

    if replies:
        confirmation_message += "\n\nUpdate Results:"
        for i, reply in enumerate(replies, 1):
            if "createSlide" in reply:
                slide_id = reply["createSlide"].get("objectId", "Unknown")
                confirmation_message += (
                    f"\n  Request {i}: Created slide with ID {slide_id}"
                )
            elif "createShape" in reply:
                shape_id = reply["createShape"].get("objectId", "Unknown")
                confirmation_message += (
                    f"\n  Request {i}: Created shape with ID {shape_id}"
                )
            else:
                confirmation_message += f"\n  Request {i}: Operation completed"

    logger.info(f"Batch update completed successfully for {user_google_email}")
    return confirmation_message


@server.tool()
@handle_http_errors("create_slide_text_box", service_type="slides")
@require_google_service("slides", "slides")
async def create_slide_text_box(
    service,
    user_google_email: str,
    presentation_id: str,
    slide_id: str,
    text: str,
    x: float = 100,
    y: float = 100,
    width: float = 400,
    height: float = 100,
) -> str:
    """
    Create a text box with text on a specific slide.
    
    This is the CORRECT way to add text to a slide. You cannot insert text
    directly into a slide object - you must create a text box first.

    Args:
        user_google_email (str): The user's Google email address. Required.
        presentation_id (str): The ID of the presentation.
        slide_id (str): The object ID of the slide/page to add text to.
                        Get this from get_presentation() output.
        text (str): The text content to add.
        x (float): X position in points from left edge. Defaults to 100.
        y (float): Y position in points from top edge. Defaults to 100.
        width (float): Width of text box in points. Defaults to 400.
        height (float): Height of text box in points. Defaults to 100.

    Returns:
        str: Details about the created text box.
    """
    logger.info(
        f"[create_slide_text_box] Invoked. Email: '{user_google_email}', "
        f"Presentation: '{presentation_id}', Slide: '{slide_id}'"
    )

    # Generate the batch requests for creating text box with text
    text_box_id = _generate_object_id()
    requests = _create_text_box_requests(
        slide_id=slide_id,
        text=text,
        x=x,
        y=y,
        width=width,
        height=height,
        object_id=text_box_id,
    )

    body = {"requests": requests}

    result = await asyncio.to_thread(
        service.presentations()
        .batchUpdate(presentationId=presentation_id, body=body)
        .execute
    )

    confirmation_message = f"""Text Box Created Successfully for {user_google_email}:
- Presentation ID: {presentation_id}
- Slide ID: {slide_id}
- Text Box ID: {text_box_id}
- Position: ({x}, {y}) points
- Size: {width} x {height} points
- Text: "{text[:50]}{'...' if len(text) > 50 else ''}"
- URL: https://docs.google.com/presentation/d/{presentation_id}/edit"""

    logger.info(f"Text box created successfully for {user_google_email}")
    return confirmation_message


@server.tool()
@handle_http_errors("add_slide_with_text", service_type="slides")
@require_google_service("slides", "slides")
async def add_slide_with_text(
    service,
    user_google_email: str,
    presentation_id: str,
    title: str = "",
    body_text: str = "",
    insertion_index: int = -1,
) -> str:
    """
    Add a new slide with optional title and body text.
    
    This creates a new slide and adds text boxes for title and body content.

    Args:
        user_google_email (str): The user's Google email address. Required.
        presentation_id (str): The ID of the presentation.
        title (str): Optional title text for the slide.
        body_text (str): Optional body text for the slide.
        insertion_index (int): Position to insert the slide. -1 = end of presentation.

    Returns:
        str: Details about the created slide and text boxes.
    """
    logger.info(
        f"[add_slide_with_text] Invoked. Email: '{user_google_email}', "
        f"Presentation: '{presentation_id}'"
    )

    slide_id = f"Slide_{uuid.uuid4().hex[:12]}"
    requests = []

    # Create the slide
    create_slide_request = {
        "createSlide": {
            "objectId": slide_id,
            "slideLayoutReference": {"predefinedLayout": "BLANK"},
        }
    }
    if insertion_index >= 0:
        create_slide_request["createSlide"]["insertionIndex"] = insertion_index
    
    requests.append(create_slide_request)

    created_elements = []

    # Add title text box if title is provided
    if title:
        title_box_id = f"Title_{uuid.uuid4().hex[:12]}"
        requests.extend([
            {
                "createShape": {
                    "objectId": title_box_id,
                    "shapeType": "TEXT_BOX",
                    "elementProperties": {
                        "pageObjectId": slide_id,
                        "size": {
                            "width": {"magnitude": 600, "unit": "PT"},
                            "height": {"magnitude": 50, "unit": "PT"},
                        },
                        "transform": {
                            "scaleX": 1,
                            "scaleY": 1,
                            "translateX": 50,
                            "translateY": 30,
                            "unit": "PT",
                        },
                    },
                }
            },
            {
                "insertText": {
                    "objectId": title_box_id,
                    "insertionIndex": 0,
                    "text": title,
                }
            },
        ])
        created_elements.append(f"Title box: {title_box_id}")

    # Add body text box if body_text is provided
    if body_text:
        body_box_id = f"Body_{uuid.uuid4().hex[:12]}"
        requests.extend([
            {
                "createShape": {
                    "objectId": body_box_id,
                    "shapeType": "TEXT_BOX",
                    "elementProperties": {
                        "pageObjectId": slide_id,
                        "size": {
                            "width": {"magnitude": 600, "unit": "PT"},
                            "height": {"magnitude": 300, "unit": "PT"},
                        },
                        "transform": {
                            "scaleX": 1,
                            "scaleY": 1,
                            "translateX": 50,
                            "translateY": 100,
                            "unit": "PT",
                        },
                    },
                }
            },
            {
                "insertText": {
                    "objectId": body_box_id,
                    "insertionIndex": 0,
                    "text": body_text,
                }
            },
        ])
        created_elements.append(f"Body box: {body_box_id}")

    body = {"requests": requests}

    result = await asyncio.to_thread(
        service.presentations()
        .batchUpdate(presentationId=presentation_id, body=body)
        .execute
    )

    elements_str = "\n".join(f"  - {elem}" for elem in created_elements) if created_elements else "  - None (empty slide)"

    confirmation_message = f"""Slide Created Successfully for {user_google_email}:
- Presentation ID: {presentation_id}
- New Slide ID: {slide_id}
- Position: {'End of presentation' if insertion_index < 0 else f'Index {insertion_index}'}
- Created Elements:
{elements_str}
- URL: https://docs.google.com/presentation/d/{presentation_id}/edit"""

    logger.info(f"Slide with text created successfully for {user_google_email}")
    return confirmation_message


@server.tool()
@handle_http_errors("get_page", is_read_only=True, service_type="slides")
@require_google_service("slides", "slides_read")
async def get_page(
    service, user_google_email: str, presentation_id: str, page_object_id: str
) -> str:
    """
    Get details about a specific page (slide) in a presentation.

    Args:
        user_google_email (str): The user's Google email address. Required.
        presentation_id (str): The ID of the presentation.
        page_object_id (str): The object ID of the page/slide to retrieve.

    Returns:
        str: Details about the specific page including elements and layout.
    """
    logger.info(
        f"[get_page] Invoked. Email: '{user_google_email}', Presentation: '{presentation_id}', Page: '{page_object_id}'"
    )

    result = await asyncio.to_thread(
        service.presentations()
        .pages()
        .get(presentationId=presentation_id, pageObjectId=page_object_id)
        .execute
    )

    page_type = result.get("pageType", "Unknown")
    page_elements = result.get("pageElements", [])

    elements_info = []
    for element in page_elements:
        element_id = element.get("objectId", "Unknown")
        if "shape" in element:
            shape_type = element["shape"].get("shapeType", "Unknown")
            elements_info.append(f"  Shape: ID {element_id}, Type: {shape_type}")
        elif "table" in element:
            table = element["table"]
            rows = table.get("rows", 0)
            cols = table.get("columns", 0)
            elements_info.append(f"  Table: ID {element_id}, Size: {rows}x{cols}")
        elif "line" in element:
            line_type = element["line"].get("lineType", "Unknown")
            elements_info.append(f"  Line: ID {element_id}, Type: {line_type}")
        else:
            elements_info.append(f"  Element: ID {element_id}, Type: Unknown")

    confirmation_message = f"""Page Details for {user_google_email}:
- Presentation ID: {presentation_id}
- Page ID: {page_object_id}
- Page Type: {page_type}
- Total Elements: {len(page_elements)}

Page Elements:
{chr(10).join(elements_info) if elements_info else "  No elements found"}"""

    logger.info(f"Page retrieved successfully for {user_google_email}")
    return confirmation_message


@server.tool()
@handle_http_errors("get_page_thumbnail", is_read_only=True, service_type="slides")
@require_google_service("slides", "slides_read")
async def get_page_thumbnail(
    service,
    user_google_email: str,
    presentation_id: str,
    page_object_id: str,
    thumbnail_size: str = "MEDIUM",
) -> str:
    """
    Generate a thumbnail URL for a specific page (slide) in a presentation.

    Args:
        user_google_email (str): The user's Google email address. Required.
        presentation_id (str): The ID of the presentation.
        page_object_id (str): The object ID of the page/slide.
        thumbnail_size (str): Size of thumbnail ("LARGE", "MEDIUM", "SMALL"). Defaults to "MEDIUM".

    Returns:
        str: URL to the generated thumbnail image.
    """
    logger.info(
        f"[get_page_thumbnail] Invoked. Email: '{user_google_email}', Presentation: '{presentation_id}', Page: '{page_object_id}', Size: '{thumbnail_size}'"
    )

    result = await asyncio.to_thread(
        service.presentations()
        .pages()
        .getThumbnail(
            presentationId=presentation_id,
            pageObjectId=page_object_id,
            thumbnailProperties_thumbnailSize=thumbnail_size,
            thumbnailProperties_mimeType="PNG",
        )
        .execute
    )

    thumbnail_url = result.get("contentUrl", "")

    confirmation_message = f"""Thumbnail Generated for {user_google_email}:
- Presentation ID: {presentation_id}
- Page ID: {page_object_id}
- Thumbnail Size: {thumbnail_size}
- Thumbnail URL: {thumbnail_url}

You can view or download the thumbnail using the provided URL."""

    logger.info(f"Thumbnail generated successfully for {user_google_email}")
    return confirmation_message


# Create comment management tools for slides
_comment_tools = create_comment_tools("presentation", "presentation_id")
read_presentation_comments = _comment_tools["read_comments"]
create_presentation_comment = _comment_tools["create_comment"]
reply_to_presentation_comment = _comment_tools["reply_to_comment"]
resolve_presentation_comment = _comment_tools["resolve_comment"]

# Aliases for backwards compatibility and intuitive naming
read_slide_comments = read_presentation_comments
create_slide_comment = create_presentation_comment
reply_to_slide_comment = reply_to_presentation_comment
resolve_slide_comment = resolve_presentation_comment
