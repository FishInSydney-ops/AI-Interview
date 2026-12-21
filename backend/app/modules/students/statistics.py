"""Read student statistics without multiplying answers by course or session rows."""

from sqlalchemy import func, select

from app.infrastructure.models import (
    course,
    interview_session,
    practice_answer,
    practice_session,
)
from app.infrastructure.models import student_episode_completion as completion


def learning_statistics(db, student_ids):
    if not student_ids:
        return {}
    sessions = practice_session.c
    answers = practice_answer.c
    episodes = completion.c
    interviews = interview_session.c
    stats = {
        key: dict(
            answered_count=0,
            correct_count=0,
            accuracy=None,
            completed_practice_count=0,
            learning_days=0,
            completed_courses=0,
            interview_count=0,
        )
        for key in student_ids
    }
    # Answers from unfinished sessions count towards accuracy but do not create learning days.
    attempts = (
        select(sessions.student_id, func.count(), func.sum(answers.is_correct))
        .select_from(practice_session)
        .join(practice_answer, answers.session_id == sessions.id)
        .where(sessions.student_id.in_(student_ids))
        .group_by(sessions.student_id)
    )
    for key, total, correct in db.execute(attempts):
        stats[key].update(
            answered_count=total, correct_count=int(correct), accuracy=int(correct) / total
        )

    day = func.date(func.convert_tz(sessions.completed_at, "+00:00", "+08:00"))
    practices = (
        select(sessions.student_id, func.count(), func.count(day.distinct()))
        .where(sessions.student_id.in_(student_ids), sessions.status == "completed")
        .group_by(sessions.student_id)
    )
    for key, total, days in db.execute(practices):
        stats[key].update(completed_practice_count=total, learning_days=days)

    # Episode numbers are unique per learner and course. Ignore withdrawn or out-of-range marks.
    completed = (
        select(episodes.student_id, episodes.course_id)
        .select_from(completion)
        .join(course, course.c.id == episodes.course_id)
        .where(
            episodes.student_id.in_(student_ids),
            episodes.revoked_at.is_(None),
            episodes.episode_number <= course.c.total_episodes,
            course.c.deleted_at.is_(None),
        )
        .group_by(episodes.student_id, episodes.course_id, course.c.total_episodes)
        .having(func.count() == course.c.total_episodes)
        .subquery()
    )
    courses = select(completed.c.student_id, func.count()).group_by(completed.c.student_id)
    for key, total in db.execute(courses):
        stats[key]["completed_courses"] = total

    completed_interviews = (
        select(interviews.student_id, func.count())
        .where(interviews.student_id.in_(student_ids), interviews.status == "completed")
        .group_by(interviews.student_id)
    )
    for key, total in db.execute(completed_interviews):
        stats[key]["interview_count"] = int(total)
    return stats
