from app.repositories.interface import RepositoryInterface


class EvaluationService:
    def __init__(self, repository: RepositoryInterface) -> None:
        self.repository = repository

    def get(self):
        return self.repository.get_evaluation()
