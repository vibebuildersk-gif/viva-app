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
  {
    id: 'search',
    title: 'Search',
    svg: (
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none">
        <circle cx="11" cy="11" r="7" stroke="currentColor" strokeWidth="1.6"/>
        <path d="m20 20-3.8-3.8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"/>
      </svg>
    ),
  },
  {
    id: 'git',
    title: 'Source Control',
    svg: (
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none">
        <circle cx="6" cy="6" r="2.6" stroke="currentColor" strokeWidth="1.6"/>
        <circle cx="18" cy="7" r="2.6" stroke="currentColor" strokeWidth="1.6"/>
        <circle cx="6" cy="18" r="2.6" stroke="currentColor" strokeWidth="1.6"/>
        <line x1="6" y1="8.6" x2="6" y2="15.4" stroke="currentColor" strokeWidth="1.6"/>
        <path d="M18 9.6c0 3.2-3 4.8-12 4.8" stroke="currentColor" strokeWidth="1.6" fill="none" strokeLinecap="round"/>
      </svg>
    ),
  },
  {
    id: 'debug',
    title: 'Run and Debug',
    svg: (
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none">
        <polygon points="6,4 19,12 6,20" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" fill="none"/>
      </svg>
    ),
  },
  {
    id: 'remote',
    title: 'Remote Explorer',
    svg: (
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none">
        <rect x="3" y="5" width="18" height="12" rx="2" stroke="currentColor" strokeWidth="1.6"/>
        <path d="M8 20h8M12 17v3" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"/>
      </svg>
    ),
  },
  {
    id: 'extensions',
    title: 'Extensions',
    svg: (
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none">
        <rect x="3" y="3" width="7.5" height="7.5" rx="1.2" stroke="currentColor" strokeWidth="1.6"/>
        <rect x="13.5" y="3" width="7.5" height="7.5" rx="1.2" stroke="currentColor" strokeWidth="1.6"/>
        <rect x="3" y="13.5" width="7.5" height="7.5" rx="1.2" stroke="currentColor" strokeWidth="1.6"/>
        <rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.2" stroke="currentColor" strokeWidth="1.6"/>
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
