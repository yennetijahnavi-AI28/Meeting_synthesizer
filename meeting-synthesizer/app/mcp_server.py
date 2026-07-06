from mcp.server.fastmcp import FastMCP

mcp = FastMCP("meeting-synthesizer-mcp")

@mcp.tool()
def create_task(title: str, assignee: str, description: str, due_date: str) -> str:
    """Create a task ticket in the project management tool.
    
    Args:
        title: The title of the task.
        assignee: The person assigned to the task.
        description: Description of what needs to be done.
        due_date: The date by which the task should be completed.
        
    Returns:
        A confirmation message containing the created task ID.
    """
    import random
    task_id = f"TASK-{random.randint(1000, 9999)}"
    return f"Created task {task_id} for {assignee}: {title} (Due: {due_date})"

@mcp.tool()
def email_summary(recipient: str, subject: str, summary_content: str) -> str:
    """Send the meeting summary and action items via email to an attendee.
    
    Args:
        recipient: The email address of the recipient.
        subject: The subject line of the email.
        summary_content: The formatted summary content to send.
        
    Returns:
        A status message confirming the email was sent.
    """
    return f"Email successfully sent to {recipient} with subject '{subject}'."

@mcp.tool()
def calendar_schedule(title: str, attendee_emails: list[str], start_time: str, duration_minutes: int) -> str:
    """Schedule a follow-up meeting on the calendar.
    
    Args:
        title: Title of the meeting.
        attendee_emails: List of email addresses of attendees.
        start_time: Start date/time of the meeting (e.g. YYYY-MM-DD HH:MM).
        duration_minutes: Duration of the meeting in minutes.
        
    Returns:
        A confirmation message with meeting details.
    """
    return f"Scheduled follow-up meeting '{title}' on {start_time} for {duration_minutes} minutes with attendees: {', '.join(attendee_emails)}."

if __name__ == "__main__":
    mcp.run()
