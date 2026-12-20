# Assistant replies captured by e2e_lesson.py (real browser, throw-away student)

Question asked each time:

> Why is every lesson showing the same demo video? Investigate the current lesson and tell me what is wrong.

## 1. Preview lesson L1, video playing, student asks the exact question

**Verified by the server just now**
- Lesson record: **HTML, 1: Getting started** (FULLSTACK-101-L1, course FULLSTACK-101, 12 lessons).
- Your account is allowed to play it (preview).
- Video files: **all 96 lessons in 8 courses stream the same file** (751 KB, fingerprint c9d3a8d79b09…). The playback endpoint marks it as a demo video.

**Reported by your browser (not independently verified)**
- Player: player state **playing**, ready state 4/4, position 4s of 20s.
- Video source: /platform/media/FULLSTACK-101-L1 (signed access token hidden).
- The page shows the “demo video” label: yes.
- Monitoring is off, so I can't see your recent browser events (you can turn it on in your dashboard).

**What's wrong:** nothing is broken on your side. The demo catalogue contains only one sample video, and the server sends that same file for every lesson, so each lesson shows the same clip. It is a limitation of this demo's content, not a playback fault, and not something a support action can repair.

**Details for the developer** (the support assistant cannot edit source code or upload course videos, so I haven't changed anything and won't claim to have fixed this):
- backend/app/platform/media.py:31 — `asset_for()` returns the single demo clip for every lesson id; `is_demo()` is therefore always true.
- backend/app/api/v1/platform.py:97 / backend/app/api/v1/platform.py:109 — authorise and stream whatever `asset_for()` returns.
- backend/app/platform/catalog.py — lesson entries have no video field. Fix: add per-lesson video assets and a lesson-to-file mapping in `asset_for()`; `demo_video` then becomes false automatically for lessons that have their own file.

## 2. Lesson L2, student NOT enrolled (playback refused with 403), same question

**Verified by the server just now**
- Lesson record: **HTML, 2: Hands-on practice** (FULLSTACK-101-L2, course FULLSTACK-101, 12 lessons).
- Access check: **denied** (NOT_ENROLLED).
- Video files: **all 96 lessons in 8 courses stream the same file** (751 KB, fingerprint c9d3a8d79b09…). The playback endpoint marks it as a demo video.

**Reported by your browser (not independently verified)**
- Player: player state **blocked**, playback request returned HTTP 403 (NOT_ENROLLED).
- Monitoring is off, so I can't see your recent browser events (you can turn it on in your dashboard).

**What I found:** The server refuses playback for your account: NOT_ENROLLED — You are not enrolled in this course yet. That is an account/enrolment state problem, not a video problem. Tell me “my lesson video isn't playing” and I'll take you through the access steps one by one, or press **Talk to a human**.

## 3. Lesson L2 after the student enrolled, same question

**Verified by the server just now**
- Lesson record: **HTML, 2: Hands-on practice** (FULLSTACK-101-L2, course FULLSTACK-101, 12 lessons).
- Your account is allowed to play it (ok).
- Video files: **all 96 lessons in 8 courses stream the same file** (751 KB, fingerprint c9d3a8d79b09…). The playback endpoint marks it as a demo video.

**Reported by your browser (not independently verified)**
- Player: player state **paused**, ready state 4/4, position 0s of 20s.
- Video source: /platform/media/FULLSTACK-101-L2 (signed access token hidden).
- The page shows the “demo video” label: yes.
- Monitoring is off, so I can't see your recent browser events (you can turn it on in your dashboard).

**What's wrong:** nothing is broken on your side. The demo catalogue contains only one sample video, and the server sends that same file for every lesson, so each lesson shows the same clip. It is a limitation of this demo's content, not a playback fault, and not something a support action can repair.

**Details for the developer** (the support assistant cannot edit source code or upload course videos, so I haven't changed anything and won't claim to have fixed this):
- backend/app/platform/media.py:31 — `asset_for()` returns the single demo clip for every lesson id; `is_demo()` is therefore always true.
- backend/app/api/v1/platform.py:97 / backend/app/api/v1/platform.py:109 — authorise and stream whatever `asset_for()` returns.
- backend/app/platform/catalog.py — lesson entries have no video field. Fix: add per-lesson video assets and a lesson-to-file mapping in `asset_for()`; `demo_video` then becomes false automatically for lessons that have their own file.
