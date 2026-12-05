from contextlib import contextmanager
from datetime import datetime
import csv, hashlib, io, json, os, platform, random, sys, time
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

workspace=Path(__file__).resolve().parent
app=workspace/'druzhba_project'
assert app.is_dir()
delivery=workspace/'Прогон'
delivery.mkdir(exist_ok=False)
(delivery/'Данные').mkdir()
sys.dont_write_bytecode=True
os.environ.setdefault('MPLCONFIGDIR', str(delivery/'matplotlib-cache'))
sys.path.insert(0,str(app))
os.chdir(app)
from DataBase import DB
from Generator import Generator
import matplotlib
import docx

def write(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def digest(text):
    return hashlib.sha256(json.dumps(text,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def content_signature(tasks):
    return digest([(task['text'],task.get('image',[])) for task in tasks])

def run_subject(name, subject, positions, total, seed):
    folder=delivery/'Данные'/name
    folder.mkdir(exist_ok=True,parents=True)
    (folder/'variants').mkdir(exist_ok=True)
    db=DB(f'{name}_data.json')
    df=db.load()
    generator=Generator(subject,total,db)
    rng=random.Random(seed)
    ids_seen=set()
    contents_seen=set()
    records=[]
    retries=0
    start=time.perf_counter()
    for _ in range(500):
        selected=[]
        def choose(seq):
            result=rng.choice(seq)
            if isinstance(result,dict):
                selected.append(result)
            return result
        t0=time.perf_counter()
        try:
            with patch.object(random,'randint',rng.randint), patch.object(random,'shuffle',rng.shuffle), patch.object(random,'choice',choose):
                tasks=generator.generate()
        except ValueError:
            retries+=1
            continue
        t1=time.perf_counter()
        assert len(tasks)==len(selected)==positions
        assert [x['positionId'] for x in selected]==list(range(1,positions+1))
        assert all(x['subjectId']==subject for x in selected)
        assert sum(x['difficulty'] for x in selected)==total
        if name=='math':
            assert len({x['prototypeId'] for x in selected[:5]})==1
        ids=tuple(x['taskId'] for x in selected)
        content=content_signature(selected)
        if ids in ids_seen or content in contents_seen:
            retries+=1
            continue
        path=Path(generator.render(tasks,out_dir=str(folder/'variants'),assets_dir=str(app/'Assets')))
        t2=time.perf_counter()
        pathname=f'{name}_variant_{len(records)+1:02d}.docx'
        dest=path.with_name(pathname)
        if dest.exists():
            raise FileExistsError(dest)
        path.rename(dest)
        with ZipFile(dest) as doc:
            assert doc.testzip() is None
            xml=doc.read('word/document.xml')
            assert b'w:document' in xml
        ids_seen.add(ids)
        contents_seen.add(content)
        records.append(dict(variant_id=f'{name.upper()}-{len(records)+1:02d}',
                            subject_id=subject, task_count=positions,difficulty=total,
                            task_ids=list(ids),prototype_ids=[x['prototypeId'] for x in selected],
                            task_difficulties=[x['difficulty'] for x in selected],content_sha256=content,
                            docx=f'variants/{pathname}',selection_seconds=round(t1-t0,6),
                            export_seconds=round(t2-t1,6)))
        if len(records)%10==0:
            print(name,len(records),f'{time.perf_counter()-start:.1f} с',flush=True)
        if len(records)==50:
            break
    assert len(records)==50,(name,len(records))
    bench=dict(subject=name,subject_id=subject,difficulty=total,positions=positions,seed=seed,
               bank_records=len(df),accepted=len(records),discarded=retries,
               unique_compositions=len(ids_seen),unique_contents=len(contents_seen),
               elapsed_seconds=round(time.perf_counter()-start,3),
               max_selection_seconds=max(x['selection_seconds'] for x in records),
               max_export_seconds=max(x['export_seconds'] for x in records))
    write(folder/'variants.json',{'schema_version':1,'subject_id':subject,'variants':records})
    return bench, records

all_start=time.perf_counter()
subjects=[
    run_subject('math','MATH-OGE',25,75,260505),
    run_subject('phys','PHYS-OGE',22,66,260506)
]
results={'run_date_local':datetime.now().astimezone().isoformat(timespec='seconds'),
         'source_commit':'3838f377fe90b869445fcc8b9d1361b7980adbaf',
         'python':platform.python_version(),'os':platform.platform(),
         'python_docx':docx.__version__,'matplotlib':matplotlib.__version__,
         'pandas':__import__('pandas').__version__,
         'logical_processors':os.cpu_count(),
         'scope':'Direct Generator.generate and Generator.render through an external harness, without GUI',
         'elapsed_seconds':round(time.perf_counter()-all_start,3),
         'subjects':[x[0] for x in subjects]}
write(delivery/'Данные'/'run_results.json',results)
fields=['variant_id','subject_id','task_count','difficulty','selection_seconds','export_seconds','docx','task_ids']
with (delivery/'Данные'/'variant_index.csv').open('w',encoding='utf-8-sig',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=fields,delimiter=';')
    writer.writeheader()
    for _,records in subjects:
        for record in records:
            row={k:record[k] for k in fields}
            row['task_ids']=' '.join(map(str,row['task_ids']))
            row['docx']=('math/' if row['subject_id']=='MATH-OGE' else 'phys/')+row['docx']
            writer.writerow(row)
print(json.dumps(results,ensure_ascii=False),flush=True)

