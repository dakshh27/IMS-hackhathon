"""RFC 5545 iCalendar (.ics) generation service for InterviewFlow."""

from datetime import timezone

from icalendar import Calendar, Event, vCalAddress, vText

from app.config import get_settings
from app.models import Interview
from app.utils.timezone import format_ist_human, utc_now


def build_interview_ics(interview: Interview, method: str = "REQUEST") -> bytes:
    """
    Build a valid .ics calendar invitation, update, or cancellation for an interview.
    Uses stable UID and sequence number so calendar clients update or cancel cleanly.
    """
    settings = get_settings()
    method_upper = method.upper()
    if method_upper not in {"REQUEST", "CANCEL"}:
        method_upper = "REQUEST"

    cal = Calendar()
    cal.add("prodid", "-//InterviewFlow//Interview Scheduling Platform//EN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", method_upper)
    cal.add("x-wr-timezone", "Asia/Kolkata")

    event = Event()
    event.add("uid", interview.uid)
    event.add("sequence", interview.ics_sequence)
    event.add("dtstamp", utc_now().replace(tzinfo=timezone.utc))
    event.add("dtstart", interview.scheduled_start_utc.replace(tzinfo=timezone.utc))
    event.add("dtend", interview.scheduled_end_utc.replace(tzinfo=timezone.utc))

    candidate_name = interview.candidate.full_name if interview.candidate else "Candidate"
    candidate_email = interview.candidate.email if interview.candidate else ""
    role_title = interview.job_role.title if interview.job_role else "Role"

    participant_names: list[str] = []
    participant_emails: list[tuple[str, str]] = []
    if interview.participants:
        for part in interview.participants:
            if part.interviewer and part.interviewer.user:
                name = part.interviewer.user.full_name
                email = part.interviewer.user.email
                participant_names.append(name)
                participant_emails.append((name, email))
    elif interview.primary_interviewer and interview.primary_interviewer.user:
        name = interview.primary_interviewer.user.full_name
        email = interview.primary_interviewer.user.email
        participant_names.append(name)
        participant_emails.append((name, email))

    interviewers_display = ", ".join(participant_names) if participant_names else "Interviewer"
    ist_start_str = format_ist_human(interview.scheduled_start_utc) or ""
    ist_end_str = format_ist_human(interview.scheduled_end_utc) or ""

    if method_upper == "CANCEL":
        summary = f"CANCELLED: {interview.title}"
        event.add("status", "CANCELLED")
    else:
        summary = interview.title
        event.add("status", "CONFIRMED")

    event.add("summary", summary)
    event.add("location", f"{interview.location} | {interview.meeting_link}")
    event.add("url", interview.meeting_link)

    description_lines = [
        f"InterviewFlow - {interview.interview_type.value.replace('_', ' ').title()} Interview",
        f"Candidate: {candidate_name} ({candidate_email})",
        f"Interviewer(s): {interviewers_display}",
        f"Job Role: {role_title}",
        f"Start (IST): {ist_start_str}",
        f"End (IST): {ist_end_str}",
        f"Duration: {interview.duration_minutes} minutes",
        f"Meeting Link: {interview.meeting_link}",
        f"Location: {interview.location}",
    ]
    if interview.notes:
        description_lines.append(f"Notes: {interview.notes}")
    if method_upper == "CANCEL" and interview.cancelled_reason:
        description_lines.append(f"Cancellation Reason: {interview.cancelled_reason}")

    event.add("description", "\n".join(description_lines))

    organizer = vCalAddress(f"MAILTO:{settings.SMTP_FROM_EMAIL}")
    organizer.params["cn"] = vText(settings.SMTP_FROM_NAME)
    event["organizer"] = organizer

    if candidate_email:
        cand_addr = vCalAddress(f"MAILTO:{candidate_email}")
        cand_addr.params["cn"] = vText(candidate_name)
        cand_addr.params["role"] = vText("REQ-PARTICIPANT")
        cand_addr.params["partstat"] = vText("ACCEPTED")
        event.add("attendee", cand_addr, encode=0)

    for p_name, p_email in participant_emails:
        int_addr = vCalAddress(f"MAILTO:{p_email}")
        int_addr.params["cn"] = vText(p_name)
        int_addr.params["role"] = vText("REQ-PARTICIPANT")
        int_addr.params["partstat"] = vText("NEEDS-ACTION")
        event.add("attendee", int_addr, encode=0)

    cal.add_component(event)
    return cal.to_ical()
