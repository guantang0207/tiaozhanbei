from sqlalchemy import select
from sqlalchemy.orm import Session

from app.algorithms.contracts import VARIANT_ALGORITHM_VERSION
from app.algorithms.pipeline import enqueue_extraction_job
from app.core.auth import current_user_id
from app.core.http import ApiError
from app.core.idempotency import complete_idempotency, reserve_idempotency
from app.core.jobs import enqueue_unique_job
from app.models import AlgorithmJob, Course, Material, Question, Submission
from app.services import is_correct


VARIANT_PAYLOAD = {
    "count": 3,
    "constraints": {
        "sameKnowledgePoints": True,
        "difficultyDelta": 1,
        "avoidDuplicateStem": True,
    },
    "algorithmVersion": VARIANT_ALGORITHM_VERSION,
}


class SqlAlchemyJobRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def _serialize_job(job: AlgorithmJob) -> dict:
        return {
            "id": job.id,
            "kind": job.kind,
            "status": job.status,
            "stage": job.stage,
            "progress": job.progress,
            "attempts": job.attempt_count,
            "result": job.output_payload,
            "error": job.error,
            "errorCode": job.error_code,
            "retryAt": job.available_at.isoformat() if job.available_at else None,
        }

    def _get_course(self, course_id: str) -> Course:
        course = self._session.scalar(
            select(Course).where(
                Course.id == course_id,
                Course.user_id == current_user_id(self._session),
            )
        )
        if course is None:
            raise ApiError(status_code=404, code=3001, message="课程不存在")
        return course

    def _get_question(self, question_id: str) -> Question:
        question = self._session.scalar(
            select(Question)
            .join(Course, Course.id == Question.course_id)
            .where(
                Question.id == question_id,
                Course.user_id == current_user_id(self._session),
            )
        )
        if question is None:
            raise ApiError(status_code=404, code=5002, message="题目不存在")
        return question

    def _enqueue_idempotent(
        self,
        *,
        scope: str,
        idempotency_key: str | None,
        request_value: dict,
        kind: str,
        course_id: str | None = None,
        question_id: str | None = None,
        payload: dict | None = None,
        dedup_key: str | None = None,
    ) -> dict:
        reservation = reserve_idempotency(
            self._session,
            scope=scope,
            key=idempotency_key,
            request_value=request_value,
        )
        if reservation.is_replay:
            assert isinstance(reservation.replay_payload, dict)
            return reservation.replay_payload
        job, _created = enqueue_unique_job(
            self._session,
            kind=kind,
            course_id=course_id,
            question_id=question_id,
            payload=payload,
            dedup_key=dedup_key,
        )
        result = self._serialize_job(job)
        complete_idempotency(reservation, result)
        self._session.commit()
        return result

    def _freeze_variant_request(self, question: Question) -> tuple[dict, dict, str]:
        user_id = current_user_id(self._session)
        submission = self._session.scalar(
            select(Submission)
            .where(
                Submission.question_id == question.id,
                Submission.course_id == question.course_id,
                Submission.user_id == user_id,
                Submission.correct.is_(False),
                Submission.action == "submit",
            )
            .order_by(Submission.created_at.desc(), Submission.id.desc())
            .limit(1)
        )
        if submission is None:
            raise ApiError(
                status_code=404,
                code=6001,
                message="没有可用于诊断的错误作答",
            )
        payload = {
            "sourceSubmissionId": submission.id,
            **VARIANT_PAYLOAD,
        }
        request_value = {
            "questionId": question.id,
            "sourceSubmissionId": submission.id,
        }
        dedup_key = (
            f"variant_generation:question:{question.id}:submission:{submission.id}"
        )
        return payload, request_value, dedup_key

    def enqueue_extraction(
        self, *, request: dict, idempotency_key: str | None
    ) -> dict:
        course_id = request.get("courseId")
        if not course_id:
            raise ApiError(status_code=400, code=1001, message="courseId 必填")
        self._get_course(course_id)
        requested_ids = request.get("payload", {}).get("materialIds")
        query = select(Material.id).where(Material.course_id == course_id)
        if requested_ids:
            query = query.where(Material.id.in_(requested_ids))
        material_ids = list(self._session.scalars(query).all())
        if requested_ids and set(material_ids) != set(requested_ids):
            raise ApiError(status_code=400, code=4005, message="包含不属于该课程的资料")
        if not material_ids:
            raise ApiError(status_code=400, code=4001, message="请先上传至少一个课程资料文件")
        reservation = reserve_idempotency(
            self._session,
            scope=f"course:{course_id}:knowledge-extraction",
            key=idempotency_key,
            request_value=request,
        )
        if reservation.is_replay:
            assert isinstance(reservation.replay_payload, dict)
            return reservation.replay_payload
        job = enqueue_extraction_job(
            self._session,
            course_id=course_id,
            material_ids=material_ids,
        )
        result = self._serialize_job(job)
        complete_idempotency(reservation, result)
        self._session.commit()
        return result

    def enqueue_planning(
        self, *, request: dict, idempotency_key: str | None
    ) -> dict:
        course_id = request.get("courseId")
        if not course_id:
            raise ApiError(status_code=400, code=1001, message="courseId 必填")
        self._get_course(course_id)
        return self._enqueue_idempotent(
            scope=f"course:{course_id}:practice-planning",
            idempotency_key=idempotency_key,
            request_value=request,
            kind="practice_planning",
            course_id=course_id,
            payload=request.get("payload", {}),
        )

    def enqueue_variants(
        self, *, request: dict, idempotency_key: str | None
    ) -> dict:
        question_id = request.get("questionId")
        if not question_id:
            raise ApiError(status_code=400, code=1001, message="questionId 必填")
        question = self._get_question(question_id)
        payload, request_value, dedup_key = self._freeze_variant_request(question)
        return self._enqueue_idempotent(
            scope=f"question:{question.id}:variant-generation",
            idempotency_key=idempotency_key,
            request_value=request_value,
            kind="variant_generation",
            course_id=question.course_id,
            question_id=question.id,
            payload=payload,
            dedup_key=dedup_key,
        )

    def get_job(self, job_id: str) -> dict:
        job = self._session.scalar(
            select(AlgorithmJob)
            .join(Course, Course.id == AlgorithmJob.course_id)
            .where(
                AlgorithmJob.id == job_id,
                Course.user_id == current_user_id(self._session),
            )
        )
        if job is None:
            raise ApiError(status_code=404, code=7009, message="算法任务不存在")
        return self._serialize_job(job)

    def latest_course_job(self, course_id: str, kind: str) -> dict | None:
        self._get_course(course_id)
        job = self._session.scalar(
            select(AlgorithmJob)
            .where(
                AlgorithmJob.course_id == course_id,
                AlgorithmJob.kind == kind,
            )
            .order_by(AlgorithmJob.created_at.desc())
            .limit(1)
        )
        return self._serialize_job(job) if job else None

    def generate_questions(
        self, *, request: dict, idempotency_key: str | None
    ) -> dict:
        course_id = request["courseId"]
        self._get_course(course_id)
        return self._enqueue_idempotent(
            scope=f"course:{course_id}:question-generation",
            idempotency_key=idempotency_key,
            request_value=request,
            kind="practice_planning",
            course_id=course_id,
            payload=request,
        )

    def generate_variants(
        self, *, question_id: str, idempotency_key: str | None
    ) -> dict:
        question = self._get_question(question_id)
        payload, request_value, dedup_key = self._freeze_variant_request(question)
        return self._enqueue_idempotent(
            scope=f"question:{question.id}:variant-generation",
            idempotency_key=idempotency_key,
            request_value=request_value,
            kind="variant_generation",
            course_id=question.course_id,
            question_id=question.id,
            payload=payload,
            dedup_key=dedup_key,
        )

    def analyze(self, *, question_id: str, answer: str | None) -> dict:
        question = self._get_question(question_id)
        if not answer:
            raise ApiError(status_code=400, code=5004, message="请先提交答案")
        return {
            "correct": is_correct(question, answer),
            "correctAnswer": question.answer,
            "explanation": question.explanation,
        }

    def legacy_plan(self, *, course_id: str, idempotency_key: str | None) -> dict:
        self._get_course(course_id)
        return self._enqueue_idempotent(
            scope=f"course:{course_id}:practice-planning",
            idempotency_key=idempotency_key,
            request_value={"courseId": course_id},
            kind="practice_planning",
            course_id=course_id,
        )
