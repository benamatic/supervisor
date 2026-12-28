class ReadingList:
    def __init__(self):
        self._titles = []

    def add(self, title):
        if title not in self._titles:
            self._titles.append(title)

    def titles(self):
        return list(self._titles)
