"""Study task list and edits."""
from fastapi import APIRouter

from ..schemas import TaskCreate
from ..services import tasks

router = APIRouter()


@router.get("/api/tasks")
def list_tasks():
    """List study tasks with studied minutes from completed focus sessions."""
    return tasks.list_tasks()


@router.post("/api/tasks", status_code=201)
def create_task(task: TaskCreate):
    """Create a study task."""
    return tasks.create_task(task)


@router.put("/api/tasks/{task_id}")
def update_task(task_id: int, task: TaskCreate):
    """Update a study task's title, subject, due date, or estimate."""
    return tasks.update_task(task_id, task)


@router.patch("/api/tasks/{task_id}/complete")
def toggle_task(task_id: int):
    """Mark a task done, or open it again."""
    return tasks.toggle_task(task_id)


@router.delete("/api/tasks/{task_id}", status_code=204)
def delete_task(task_id: int):
    """Delete a study task."""
    tasks.delete_task(task_id)
