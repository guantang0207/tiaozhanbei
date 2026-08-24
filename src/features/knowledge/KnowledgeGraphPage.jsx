import { useState, useEffect, useCallback, useRef } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { getCourses, getKnowledgeGraph, isRequestCancelled } from '../../shared/api/client';
import AccessibleModal from '../../components/AccessibleModal';
import { RequestError, RequestEmpty } from '../../components/RequestState';
import useAbortableLoader from '../../hooks/useAbortableLoader';
import './KnowledgeGraphPage.css';

export default function KnowledgeGraphPage() {
  const { id: courseId } = useParams();
  const navigate = useNavigate();
  const [nodes, setNodes] = useState([]);
  const [edges, setEdges] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [selectedNode, setSelectedNode] = useState(null);
  const [showDetail, setShowDetail] = useState(false);
  const [courses, setCourses] = useState([]);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [scale, setScale] = useState(1);
  const canvasRef = useRef(null);
  const dragRef = useRef({ dragging: false, startX: 0, startY: 0 });
  const lastDistRef = useRef(0);

  const loadGraph = useCallback(async ({ signal } = {}) => {
    if (!courseId) {
      setNodes([]);
      setEdges([]);
      try {
        setCourses(await getCourses({ signal }));
      } catch (requestError) {
        if (!isRequestCancelled(requestError)) setError(requestError);
      }
      if (!signal?.aborted) setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await getKnowledgeGraph(courseId, { signal });
      setNodes(Array.isArray(data?.nodes) ? data.nodes : []);
      setEdges(Array.isArray(data?.edges) ? data.edges : []);
    } catch (requestError) {
      if (isRequestCancelled(requestError)) return;
      setNodes([]);
      setEdges([]);
      setError(requestError);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [courseId]);
  const startLoad = useAbortableLoader(loadGraph);

  useEffect(() => {
    void startLoad();
  }, [startLoad]);

  const findNode = (id) => nodes.find((n) => n.id === id);

  // Touch handlers
  const handleTouchStart = useCallback((e) => {
    if (e.touches.length === 2) {
      const dx = e.touches[0].clientX - e.touches[1].clientX;
      const dy = e.touches[0].clientY - e.touches[1].clientY;
      lastDistRef.current = Math.sqrt(dx * dx + dy * dy);
    } else if (e.touches.length === 1) {
      dragRef.current = { dragging: true, startX: e.touches[0].clientX, startY: e.touches[0].clientY };
    }
  }, []);

  const handleTouchMove = useCallback((e) => {
    if (e.touches.length === 2) {
      const dx = e.touches[0].clientX - e.touches[1].clientX;
      const dy = e.touches[0].clientY - e.touches[1].clientY;
      const dist = Math.sqrt(dx * dx + dy * dy);
      if (lastDistRef.current) {
        const newScale = Math.max(0.5, Math.min(2, scale * (dist / lastDistRef.current)));
        setScale(newScale);
      }
      lastDistRef.current = dist;
    } else if (e.touches.length === 1 && dragRef.current.dragging) {
      const newX = offset.x + (e.touches[0].clientX - dragRef.current.startX);
      const newY = offset.y + (e.touches[0].clientY - dragRef.current.startY);
      setOffset({ x: newX, y: newY });
      dragRef.current.startX = e.touches[0].clientX;
      dragRef.current.startY = e.touches[0].clientY;
    }
  }, [offset, scale]);

  const handleTouchEnd = useCallback(() => {
    dragRef.current.dragging = false;
  }, []);

  const handleNodeClick = (node) => {
    setSelectedNode(node);
    setShowDetail(true);
  };

  const getNodeColor = (type) => {
    switch (type) {
      case 'mastered': return '#228be6';
      case 'learning': return '#4dabf7';
      case 'unmastered': return '#c4cdd5';
      case 'center': return '#1c7ed6';
      default: return '#e8edf3';
    }
  };

  if (loading) {
    return (
      <div className="page">
        <div className="page-header">
          <button className="btn-icon" onClick={() => navigate(-1)} aria-label="返回">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <polyline points="15 18 9 12 15 6" />
            </svg>
          </button>
          <h1>知识图谱</h1>
          <div style={{ width: 40 }} />
        </div>
        <div className="kg-skeleton">
          <div className="kg-skeleton-circle" />
          <div className="kg-skeleton-line" />
        </div>
      </div>
    );
  }

  if (!courseId) {
    return (
      <div className="page">
        <div className="page-header">
          <button className="btn-icon" onClick={() => navigate(-1)} aria-label="返回">←</button>
          <h1>选择知识图谱课程</h1>
          <div style={{ width: 40 }} />
        </div>
        {error ? (
          <RequestError error={error} onRetry={startLoad} title="课程列表加载失败" />
        ) : courses.length === 0 ? (
          <div className="page-body">
            <RequestEmpty title="暂无课程" description="请先创建课程并上传资料，再查看知识图谱。" />
            <button className="btn btn-primary" onClick={() => navigate('/new-course')}>创建课程</button>
          </div>
        ) : (
          <div className="page-body">
            {courses.map(course => (
              <button
                key={course.id}
                className="menu-item"
                onClick={() => navigate(`/knowledge-graph/${course.id}`)}
              >
                <span>{course.name}</span><span aria-hidden="true">›</span>
              </button>
            ))}
          </div>
        )}
      </div>
    );
  }

  if (error) return <RequestError error={error} onRetry={startLoad} title="知识图谱加载失败" />;
  if (nodes.length === 0) return <RequestEmpty title="暂无知识图谱" description="当前课程尚未生成知识图谱。" />;

  const minX = Math.min(...nodes.map(node => node.x)) - 60;
  const maxX = Math.max(...nodes.map(node => node.x)) + 60;
  const minY = Math.min(...nodes.map(node => node.y)) - 60;
  const maxY = Math.max(...nodes.map(node => node.y)) + 60;
  const graphWidth = Math.max(320, maxX - minX);
  const graphHeight = Math.max(460, maxY - minY);

  return (
    <div className="page kg-page">
      <div className="page-header">
        <button className="btn-icon" onClick={() => navigate(-1)} aria-label="返回">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--text-dark)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="15 18 9 12 15 6" />
          </svg>
        </button>
        <h1>知识图谱</h1>
        <div style={{ width: 40 }} />
      </div>

      {/* 图谱区域 */}
      <div
        ref={canvasRef}
        className="kg-canvas"
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchEnd={handleTouchEnd}
        style={{ touchAction: 'none' }}
      >
        <div style={{
          transform: `translate(${offset.x}px, ${offset.y}px) scale(${scale})`,
          transformOrigin: 'center center',
          transition: 'transform 0.1s ease-out',
          width: '100%',
          height: 460,
          position: 'relative',
          margin: '0 auto',
          marginTop: 40,
        }}>
          <svg width="100%" height="460" viewBox={`${minX} ${minY} ${graphWidth} ${graphHeight}`} className="kg-svg">
            {/* 连线 */}
            {edges.map((edge, i) => {
              const from = findNode(edge.from);
              const to = findNode(edge.to);
              if (!from || !to) return null;
              return (
                <line
                  key={i}
                  x1={from.x}
                  y1={from.y}
                  x2={to.x}
                  y2={to.y}
                  stroke="#d0dce8"
                  strokeWidth="2"
                  strokeDasharray={to.type === 'unmastered' ? '6 3' : '0'}
                />
              );
            })}

            {/* 节点 */}
            {nodes.map((node) => (
              <g
                key={node.id}
                transform={`translate(${node.x}, ${node.y})`}
                onClick={() => handleNodeClick(node)}
                onKeyDown={event => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault();
                    handleNodeClick(node);
                  }
                }}
                role="button"
                tabIndex="0"
                aria-label={`查看知识点：${node.label.replace(/\n/g, ' ')}`}
                style={{ cursor: 'pointer' }}
              >
                {node.type === 'center' ? (
                  <>
                    <circle r="44" fill="url(#centerGrad)" />
                    <circle r="44" fill="none" stroke="#4dabf7" strokeWidth="2" opacity="0.4" />
                  </>
                ) : (
                  <circle
                    r="36"
                    fill={getNodeColor(node.type)}
                    stroke={node.type === 'unmastered' ? '#c4cdd5' : 'none'}
                    strokeWidth="2"
                  />
                )}
                <text
                  textAnchor="middle"
                  fill={node.type === 'center' ? '#fff' : node.type === 'unmastered' ? '#7a8fa6' : '#fff'}
                  fontSize={node.type === 'center' ? '14' : '11'}
                  fontWeight="600"
                  dy="0.35em"
                  pointerEvents="none"
                >
                  {node.label.split('\n').map((line, j) => (
                    <tspan key={j} x="0" dy={j === 0 ? '-0.3em' : '1.2em'}>
                      {line}
                    </tspan>
                  ))}
                </text>
              </g>
            ))}

            <defs>
              <radialGradient id="centerGrad" cx="40%" cy="40%">
                <stop offset="0%" stopColor="#4dabf7" />
                <stop offset="100%" stopColor="#1c7ed6" />
              </radialGradient>
            </defs>
          </svg>
        </div>
      </div>

      {/* 图例 */}
      <div className="kg-legend">
        <div className="legend-item">
          <span className="legend-dot" style={{ background: '#228be6' }} />
          <span>已掌握</span>
        </div>
        <div className="legend-item">
          <span className="legend-dot" style={{ background: '#c4cdd5' }} />
          <span>未掌握</span>
        </div>
      </div>

      {/* 知识点详情弹层 */}
      {showDetail && selectedNode && (
        <AccessibleModal
          overlayClassName="kg-detail-overlay"
          className="kg-detail-panel"
          onClose={() => setShowDetail(false)}
          labelledBy="knowledge-detail-title"
        >
            <div className="kg-detail-handle" />
            <h4 id="knowledge-detail-title" className="kg-detail-title">
              {selectedNode.label.replace(/\n/g, ' · ')}
            </h4>
            <div className="kg-detail-row">
              <div className="kg-detail-item">
                <span className="kg-detail-label">熟练度</span>
                <span className="kg-detail-val">
                  {selectedNode.type === 'center' ? '-' : `${selectedNode.proficiency || 0}/3`}
                </span>
              </div>
              <div className="kg-detail-item">
                <span className="kg-detail-label">状态</span>
                <span className="kg-detail-val" style={{
                  color: selectedNode.type === 'mastered' ? '#12b886' : selectedNode.type === 'learning' ? '#228BE6' : '#999'
                }}>
                  {selectedNode.type === 'mastered' ? '已掌握' : selectedNode.type === 'learning' ? '学习中' : selectedNode.type === 'center' ? '核心节点' : '未掌握'}
                </span>
              </div>
            </div>
            <button className="kg-detail-close" onClick={() => setShowDetail(false)}>
              关闭
            </button>
        </AccessibleModal>
      )}
    </div>
  );
}
