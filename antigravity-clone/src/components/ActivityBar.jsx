import './ActivityBar.css'

const topIcons = [
  {
    id: 'explorer',
    title: 'Explorer',
    svg: (
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none">
        <path d="M15 2H9a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V6l-4-4z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round"/>
        <path d="M15 2v4h4" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round"/>
        <path d="M5 7v12a2 2 0 0 0 2 2h8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"/>
      </svg>
    ),
  },
]

export default function ActivityBar({ activeView, sidebarOpen, onSelectView }) {
  return (
    <div className="activity-bar">
      <div className="activity-top">
        {topIcons.map((icon) => {
          const isActive = activeView === icon.id && sidebarOpen
          return (
            <button
              key={icon.id}
              className={`activity-icon ${isActive ? 'active' : ''}`}
              title={icon.title}
              onClick={() => onSelectView(icon.id)}
            >
              <span className="activity-icon-box">{icon.svg}</span>
            </button>
          )
        })}
      </div>
    </div>
  )
}
