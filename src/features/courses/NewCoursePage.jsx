import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ApiError,
  createCourse,
  enqueueKnowledgeExtraction,
  getErrorMessage,
  llmGeneratePlan,
  uploadCourseFiles,
  waitForAlgorithmJob,
} from '../../shared/api/client';
import AccessibleModal from '../../components/AccessibleModal';
import './NewCoursePage.css';

function describeJobProgress(job) {
  if (job.kind === 'practice_planning') {
    const planningText = {
      queued: '等待生成学习规划',
      preparing_input: '正在准备知识点',
      algorithm_running: '正在生成任务和题目',
      persisting: '正在保存学习规划',
      persisted: '学习规划已生成',
      retry_wait: '规划生成暂时失败，正在重试',
    }[job.stage] || '正在生成学习规划';
    return Number.isFinite(job.progress) ? `${planningText} ${job.progress}%` : planningText;
  }
  const stageText = {
    queued: '等待处理课程资料',
    preparing_input: '正在准备课程资料',
    algorithm_running: '正在分析课程资料',
    persisting: '正在保存知识点',
    persisted: '课程资料处理完成',
    retry_wait: '处理暂时失败，正在重试',
  }[job.stage] || '正在处理课程资料';
  return Number.isFinite(job.progress) ? `${stageText} ${job.progress}%` : stageText;
}

function createRequestId(prefix) {
  return globalThis.crypto?.randomUUID?.() || `${prefix}-${Date.now()}-${Math.random()}`;
}

const WORKFLOW_KEY = 'zhixue:new-course-workflow:v1';

function freshWorkflow() {
  return {
    version: 1,
    course: null,
    materialIds: [],
    extractionJobId: null,
    planningJobId: null,
    planningRetryRequired: false,
    courseRequestId: createRequestId('course'),
    uploadRequestId: createRequestId('upload'),
    extractionRequestId: createRequestId('extract'),
    planningRequestId: createRequestId('plan'),
  };
}

function loadWorkflow() {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(WORKFLOW_KEY));
    if (!parsed || typeof parsed !== 'object' || parsed.version !== 1) return freshWorkflow();
    const course = parsed.course?.id && typeof parsed.course.id === 'string'
      ? parsed.course
      : null;
    const materialIds = Array.isArray(parsed.materialIds)
      ? parsed.materialIds.filter(id => typeof id === 'string' && id)
      : [];
    return { ...freshWorkflow(), ...parsed, course, materialIds };
  } catch {
    return freshWorkflow();
  }
}

function saveWorkflow(workflow) {
  try {
    sessionStorage.setItem(WORKFLOW_KEY, JSON.stringify(workflow));
  } catch {
    // Private browsing can disable storage; the in-memory workflow still works.
  }
}

export default function NewCoursePage() {
  const navigate = useNavigate();
  const workflowRef = useRef(loadWorkflow());
  const [form, setForm] = useState(() => ({
    name: workflowRef.current.course?.name || '',
    goal: workflowRef.current.course?.goal || '',
    files: [],
  }));
  const [, setWorkflowVersion] = useState(0);
  const [loading, setLoading] = useState(false);
  const [showFailModal, setShowFailModal] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [processingText, setProcessingText] = useState('正在生成学习规划...');
  const activeRequestRef = useRef(null);
  const mountedRef = useRef(true);

  const updateWorkflow = (patch) => {
    workflowRef.current = { ...workflowRef.current, ...patch };
    saveWorkflow(workflowRef.current);
    setWorkflowVersion(version => version + 1);
  };

  const resetWorkflow = () => {
    activeRequestRef.current?.abort();
    workflowRef.current = freshWorkflow();
    sessionStorage.removeItem(WORKFLOW_KEY);
    setForm({ name: '', goal: '', files: [] });
    setErrorMsg('');
    setShowFailModal(false);
    setWorkflowVersion(version => version + 1);
  };

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      activeRequestRef.current?.abort();
    };
  }, []);

  const handleFileAdd = (e) => {
    const newFiles = Array.from(e.target.files);
    const total = form.files.length + newFiles.length;
    if (total > 5) { setErrorMsg('最多上传 5 个文件'); return; }
    const oversized = newFiles.find(f => f.size > 20 * 1024 * 1024);
    if (oversized) { setErrorMsg(`${oversized.name} 超过 20MB 限制`); return; }
    // 类型校验
    const invalidType = newFiles.find(f => {
      const ext = f.name.split('.').pop().toLowerCase();
      return !['pdf', 'docx', 'txt', 'md', 'markdown'].includes(ext);
    });
    if (invalidType) { setErrorMsg(`${invalidType.name} 格式不支持，仅支持 PDF、DOCX、TXT、Markdown`); return; }
    setForm(f => ({ ...f, files: [...f.files, ...newFiles] }));
    setErrorMsg('');
  };

  const handleRemoveFile = (i) => {
    setForm(f => ({ ...f, files: f.files.filter((_, idx) => idx !== i) }));
  };

  const workflow = workflowRef.current;
  const courseLocked = Boolean(workflow.course?.id);
  const filesLocked = workflow.materialIds.length > 0;
  const hasMaterials = filesLocked || form.files.length > 0;
  const canSubmit = form.name.trim() && form.goal.trim() && hasMaterials && !loading;

  const handleSubmit = async () => {
    if (loading) return;
    if (!form.name.trim()) { setErrorMsg('请输入课程名称'); return; }
    if (form.name.trim().length > 20) { setErrorMsg('课程名称不超过 20 字'); return; }
    if (!form.goal.trim()) { setErrorMsg('请描述学习目标'); return; }
    if (form.goal.trim().length > 200) { setErrorMsg('课程目标不超过 200 字'); return; }
    if (!hasMaterials) { setErrorMsg('请至少上传一份课程资料'); return; }
    setLoading(true);
    setErrorMsg('');
    setShowFailModal(false);
    setProcessingText('正在创建课程...');

    activeRequestRef.current?.abort();
    const controller = new AbortController();
    activeRequestRef.current = controller;

    let course = workflowRef.current.course;
    try {
      if (!course) {
        course = await createCourse(
          { name: form.name.trim(), goal: form.goal.trim() },
          {
            signal: controller.signal,
            idempotencyKey: workflowRef.current.courseRequestId,
          },
        );
        updateWorkflow({ course: { id: course.id, name: course.name, goal: form.goal.trim() } });
      }
      if (!course?.id) throw new Error('创建课程响应缺少课程 ID');

      let { materialIds, extractionJobId } = workflowRef.current;
      if (materialIds.length === 0) {
        setProcessingText('正在上传课程资料...');
        const uploadedFiles = await uploadCourseFiles(course.id, form.files, {
          signal: controller.signal,
          idempotencyKey: workflowRef.current.uploadRequestId,
        });
        if (!Array.isArray(uploadedFiles) || uploadedFiles.length === 0) {
          throw new ApiError({ message: '上传响应缺少文件记录', code: 1012 });
        }
        materialIds = uploadedFiles.map(file => file.id).filter(Boolean);
        const jobIds = [...new Set(uploadedFiles.map(file => file.jobId).filter(Boolean))];
        updateWorkflow({ materialIds });
        if (materialIds.length !== uploadedFiles.length || jobIds.length !== 1) {
          throw new ApiError({ message: '上传响应缺少唯一的处理任务 ID', code: 1012 });
        }
        [extractionJobId] = jobIds;
        updateWorkflow({ extractionJobId });
      } else if (!extractionJobId) {
        setProcessingText('正在重新提交资料处理任务...');
        const queuedJob = await enqueueKnowledgeExtraction(course.id, materialIds, {
          signal: controller.signal,
          idempotencyKey: workflowRef.current.extractionRequestId,
        });
        extractionJobId = queuedJob?.id;
        if (!extractionJobId) {
          throw new ApiError({ message: '任务响应缺少任务 ID', code: 1012 });
        }
        updateWorkflow({ extractionJobId });
      }

      const extractionJob = await waitForAlgorithmJob(extractionJobId, {
        signal: controller.signal,
        onProgress: job => {
          if (mountedRef.current) setProcessingText(describeJobProgress(job));
        },
      });
      let nextJobId = extractionJob.result?.nextJobId;
      if (!nextJobId && !workflowRef.current.planningRetryRequired) {
        throw new ApiError({
          message: '资料处理完成，但响应缺少自动创建的规划任务 ID',
          code: 1012,
          details: extractionJob,
        });
      }

      if (workflowRef.current.planningRetryRequired) {
        setProcessingText('正在重新创建学习规划任务...');
        const queuedPlan = await llmGeneratePlan(course.id, {
          signal: controller.signal,
          idempotencyKey: workflowRef.current.planningRequestId,
        });
        nextJobId = queuedPlan?.id;
        updateWorkflow({ planningRetryRequired: false });
      }
      if (!nextJobId) {
        throw new ApiError({ message: '规划任务响应缺少任务 ID', code: 1012 });
      }

      let planJob = {
        id: nextJobId,
        kind: 'practice_planning',
        status: 'pending',
      };
      updateWorkflow({ planningJobId: nextJobId });

      if (!planJob?.id) {
        throw new ApiError({ message: '规划任务响应缺少任务 ID', code: 1012 });
      }
      planJob = await waitForAlgorithmJob(planJob.id, {
        signal: controller.signal,
        onProgress: job => {
          if (mountedRef.current) setProcessingText(describeJobProgress(job));
        },
      });

      sessionStorage.removeItem(WORKFLOW_KEY);
      navigate(`/course/${course.id}`, {
        state: { newCreated: true, courseName: form.name.trim(), planJob },
      });
    } catch (err) {
      if (!mountedRef.current || controller.signal.aborted) return;
      if (err?.details?.job?.kind === 'knowledge_extraction') {
        updateWorkflow({ extractionJobId: null });
      }
      if (err?.details?.job?.kind === 'practice_planning') {
        updateWorkflow({
          planningJobId: null,
          planningRetryRequired: true,
          planningRequestId: createRequestId('plan'),
        });
      }
      const message = getErrorMessage(err);
      setErrorMsg(course?.id ? `课程已创建，但后续处理失败：${message}` : message);
      setShowFailModal(true);
    } finally {
      if (activeRequestRef.current === controller) {
        activeRequestRef.current = null;
        if (mountedRef.current) {
          setLoading(false);
          setProcessingText('正在生成学习规划...');
        }
      }
    }
  };

  return (
    <div className="nc-page">
      {/* 导航栏 */}
      <div className="nc-nav">
        <button className="nc-back" onClick={() => navigate(-1)}>
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#228BE6" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
          返回
        </button>
        <span className="nc-nav-title">新建课程</span>
        {courseLocked
          ? <button className="nc-back" type="button" onClick={resetWorkflow}>重新开始</button>
          : <div style={{ width: 50 }} />}
      </div>

      {/* 表单 */}
      <div className="nc-form">
        <div className="nc-field">
          <label className="nc-label" htmlFor="new-course-name">课程名称 <span className="nc-required">*</span></label>
          <input
            id="new-course-name"
            className="nc-input"
            placeholder='请输入课程名称'
            maxLength={20}
            value={form.name}
            disabled={courseLocked}
            onChange={e => { setForm(f => ({ ...f, name: e.target.value })); setErrorMsg(''); }}
          />
          <span className="nc-char-count">{form.name.length}/20</span>
        </div>

        <div className="nc-field">
          <label className="nc-label" htmlFor="new-course-goal">课程目标 <span className="nc-required">*</span></label>
          <textarea
            id="new-course-goal"
            className="nc-input-area"
            placeholder='请描述你的学习目标，系统将为你智能生成学习规划'
            maxLength={200}
            rows={4}
            value={form.goal}
            disabled={courseLocked}
            onChange={e => { setForm(f => ({ ...f, goal: e.target.value })); setErrorMsg(''); }}
          />
          <span className="nc-char-count">{form.goal.length}/200</span>
        </div>

        <div className="nc-field">
          <label className="nc-label" htmlFor="new-course-files">课程资料 <span className="nc-required">*</span></label>
          <label className="nc-upload-area" htmlFor="new-course-files">
            <input
              id="new-course-files"
              type='file'
              multiple
              accept='.pdf,.docx,.txt,.md,.markdown'
              style={{ display: 'none' }}
              onChange={handleFileAdd}
              disabled={filesLocked}
            />
            <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#228BE6" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="17 8 12 3 7 8" />
              <line x1="12" y1="3" x2="12" y2="15" />
            </svg>
            <span className="nc-upload-text">上传 PDF / DOCX / TXT / Markdown</span>
          </label>
          {form.files.length > 0 && (
            <div className="nc-file-list">
              {form.files.map((file, i) => (
                <div key={i} className="nc-file-item">
                  <span className="nc-file-name">{file.name}</span>
                  <button
                    type="button"
                    className="nc-file-remove"
                    aria-label={`移除文件 ${file.name}`}
                    onClick={() => handleRemoveFile(i)}
                  >
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#e03131" strokeWidth="2" strokeLinecap="round">
                      <line x1="18" y1="6" x2="6" y2="18" />
                      <line x1="6" y1="6" x2="18" y2="18" />
                    </svg>
                  </button>
                </div>
              ))}
            </div>
          )}
          <span className="nc-hint-text">支持 PDF、DOCX、TXT、Markdown，单文件 ≤20MB，最多 5 个</span>
          {courseLocked && (
            <span className="nc-hint-text" role="status">
              课程已创建，名称和目标已锁定；刷新页面会继续当前任务，点击“重新开始”可放弃此流程。
            </span>
          )}
        </div>
      </div>

      {/* 错误提示 */}
      {errorMsg && <div className="nc-error-msg">{errorMsg}</div>}

      {/* 提交按钮 */}
      <div className="nc-bottom-bar">
        <button
          className="nc-submit-btn"
          style={{ opacity: canSubmit ? 1 : 0.5 }}
          disabled={!canSubmit}
          onClick={handleSubmit}
        >
          {loading ? (
            <span className="nc-loading-text">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="nc-spin">
                <path d="M21 12a9 9 0 1 1-6.219-8.56" />
              </svg>
              {processingText}
            </span>
          ) : '生成学习规划'}
        </button>
      </div>

      {/* 失败弹窗 */}
      {showFailModal && (
        <AccessibleModal
          overlayClassName="nc-modal-overlay"
          className="nc-modal"
          onClose={() => setShowFailModal(false)}
          labelledBy="new-course-failure-title"
        >
            <div className="nc-modal-icon">
              <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#e03131" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="8" x2="12" y2="12" />
                <line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
            </div>
            <p id="new-course-failure-title" className="nc-modal-text">{errorMsg || '生成失败，请检查网络后重试'}</p>
            <div className="nc-modal-btns">
              <button className="nc-modal-cancel" onClick={() => setShowFailModal(false)}>取消</button>
              <button className="nc-modal-retry" onClick={handleSubmit}>重试</button>
            </div>
        </AccessibleModal>
      )}
    </div>
  );
}
