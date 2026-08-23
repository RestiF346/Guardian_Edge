import multiprocessing as mp

def burn():
    while True:
        pass

if __name__ == "__main__":
    n = mp.cpu_count()
    print(f"burning {n} cores - press Ctrl+C to stop")
    ps = [mp.Process(target=burn) for _ in range(n)]
    [p.start() for p in ps]
    try:
        for p in ps: p.join()
    except KeyboardInterrupt:
        [p.terminate() for p in ps]