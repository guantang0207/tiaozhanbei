from __future__ import annotations

from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Course, KnowledgePoint, Question, Submission, Task, WrongAnswer


def format_duration(seconds: int, *, compact: bool = True) -> str:
    hours, remainder = divmod(max(seconds, 0), 3600)
    minutes = remainder // 60
    if compact:
        return f"{hours}h {minutes}min" if hours else f"{minutes}min"
    return f"{hours}小时{minutes}分钟"


def course_mastery(db: Session, course_id: str) -> int:
    points = db.scalars(
        select(KnowledgePoint).where(
            KnowledgePoint.course_id == course_id, KnowledgePoint.is_active.is_(True)
        )
    ).all()
    if not points:
        return 0
    return round(sum(point.proficiency for point in points) / (len(points) * 3) * 100)


def serialize_task(db: Session, task: Task) -> dict:
    total = (
        db.scalar(
            select(func.count(Question.id)).where(
                Question.task_id == task.id, Question.parent_question_id.is_(None)
            )
        )
        or 0
    )
    user_id = db.info.get("current_user_id")
    progress_filters = (
        Submission.task_id == task.id,
        Submission.user_id == user_id,
        Submission.counts_for_progress.is_(True),
        Question.parent_question_id.is_(None),
    )
    done = (
        db.scalar(
            select(func.count(func.distinct(Submission.question_id)))
            .join(Question, Question.id == Submission.question_id)
            .where(*progress_filters)
        )
        if user_id
        else 0
    ) or 0
    correct = (
        db.scalar(
            select(func.count(func.distinct(Submission.question_id)))
            .join(Question, Question.id == Submission.question_id)
            .where(
                *progress_filters,
                Submission.correct.is_(True),
            )
        )
        if user_id
        else 0
    ) or 0
    done = min(done, total)
    status = (
        "done"
        if total and done >= total
        else ("doing" if task.status == "doing" or done else "pending")
    )
    if status == "done":
        desc, label = (
            f"已完成·正确率{round(correct / done * 100) if done else 0}%",
            "已掌握",
        )
    elif status == "doing":
        desc, label = f"进行中·{done}/{total}题", "练习中"
    else:
        desc, label = "未开始", "待学习"
    return {"id": task.id, "chapter": task.chapter, "status": status, "desc": desc, "label": label}


def serialize_course_summary(db: Session, course: Course, *, mastery: int | None = None) -> dict:
    active_tasks = [task for task in course.tasks if task.status != "archived"]
    return {
        "id": course.id,
        "name": course.name,
        "progress": course_mastery(db, course.id) if mastery is None else mastery,
        "time": format_duration(course.study_seconds),
        "chapters": len(active_tasks),
    }


def serialize_course_detail(db: Session, course: Course) -> dict:
    tasks = [
        serialize_task(db, task)
        for task in course.tasks
        if task.status != "archived" and task.planned_for <= date.today()
    ]
    return {
        "id": course.id,
        "name": course.name,
        "totalTime": format_duration(course.study_seconds, compact=False),
        "todayTasks": sum(task["status"] != "done" for task in tasks),
        "mastery": course_mastery(db, course.id),
        "tasks": tasks,
    }


def serialize_question(question: Question, *, completed: bool | None = None) -> dict:
    data = {
        "id": question.id,
        "question": question.question,
        "type": question.type,
        "hint": question.hint,
        "knowledgePoints": question.knowledge_points or [],
    }
    if question.options is not None:
        data["options"] = [
            {key: value for key, value in option.items() if key != "correct"}
            for option in question.options
        ]
    if completed is not None:
        data["completed"] = completed
    return data


def is_correct(question: Question, answer: str) -> bool:
    if question.type == "fill":
        return answer.strip().casefold() == question.answer.strip().casefold()
    if question.options:
        return any(
            option.get("key") == answer and option.get("correct") for option in question.options
        )
    return answer.strip().casefold() == question.answer.strip().casefold()


def update_point_proficiency(
    db: Session,
    course_id: str,
    names: list[str],
    *,
    action: str,
    correct: bool,
    used_hint: bool,
) -> None:
    for name in dict.fromkeys(names):
        point = db.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.course_id == course_id, KnowledgePoint.name == name
            )
        )
        if point is None:
            point = KnowledgePoint(course_id=course_id, name=name, proficiency=0)
            db.add(point)
        if action == "view_answer":
            point.proficiency = 0
        elif correct and not used_hint:
            point.proficiency = min(3, point.proficiency + 1)


def record_submission(
    db: Session,
    *,
    user_id: str,
    course_id: str,
    task_id: str | None,
    question: Question,
    answer: str,
    client_attempt_id: str | None = None,
    force_incorrect: bool = False,
    counts_for_progress: bool = True,
    action: str = "submit",
    used_hint: bool = False,
) -> tuple[bool, bool]:
    correct = False if force_incorrect or action == "view_answer" else is_correct(question, answer)
    effective_counts_for_progress = counts_for_progress
    if counts_for_progress:
        root_question_id = question.parent_question_id or question.id
        prior_progress = db.scalar(
            select(Submission.id)
            .join(Question, Question.id == Submission.question_id)
            .where(
                Submission.user_id == user_id,
                Submission.task_id == task_id,
                Submission.counts_for_progress.is_(True),
                or_(
                    Question.id == root_question_id,
                    Question.parent_question_id == root_question_id,
                ),
            )
            .limit(1)
        )
        effective_counts_for_progress = prior_progress is None
    db.add(
        Submission(
            user_id=user_id,
            course_id=course_id,
            task_id=task_id,
            question_id=question.id,
            answer=answer,
            correct=correct,
            counts_for_progress=effective_counts_for_progress,
            action=action,
            used_hint=used_hint,
            client_attempt_id=client_attempt_id,
        )
    )
    if not counts_for_progress or effective_counts_for_progress:
        update_point_proficiency(
            db,
            course_id,
            question.knowledge_points or [],
            action=action,
            correct=correct,
            used_hint=used_hint,
        )
    added = False
    wrong = db.scalar(
        select(WrongAnswer).where(
            WrongAnswer.user_id == user_id, WrongAnswer.question_id == question.id
        )
    )
    if not correct:
        if wrong is None:
            wrong = WrongAnswer(
                user_id=user_id, course_id=course_id, question_id=question.id, last_answer=answer
            )
            db.add(wrong)
            added = True
        else:
            wrong.last_answer = answer
    elif wrong is not None:
        wrong.reviewed_on = date.today()
    return correct, added
