from contextlib import contextmanager
from time import perf_counter

class Trace:
    def __init__(self):
        self.events=[]
        self.started=perf_counter()
    def add(self,kind,**data):
        self.events.append({"kind":kind,**data})
    @contextmanager
    def step(self,name,inputs):
        start=perf_counter(); event={"kind":"tool","name":name,"input":inputs}
        self.events.append(event)
        try:
            yield event
        except Exception as e:
            event["error"]=type(e).__name__
            raise
        finally:
            event["duration_ms"]=round((perf_counter()-start)*1000,2)
    def finish(self):
        return {"elapsed_ms":round((perf_counter()-self.started)*1000,2),"events":self.events}
