"""Small supervised record linkage baseline. Prices never influence identity."""
import csv
import re
from pathlib import Path
from difflib import SequenceMatcher
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report
from scipy.optimize import linear_sum_assignment

with Path(__file__).with_name('pairs.csv').open() as file:
    rows = list(csv.DictReader(file))

def normalize(s):
    s = re.sub(r'[^a-z0-9]+', ' ', s.lower()).strip()
    for a,b in [('type c','usb c'), ('cordless','wireless'), ('cord','cable'),
                ('display','monitor'), ('copier','printer'), ('inch','in')]:
        s = re.sub(r'\b'+a+r'\b', b, s)
    return re.sub(r'(\d) +(?=(?:gb|tb|ml|gsm|mm|cm|in|l|m)\b)', r'\1', s)

def examples(split):
    group = [r for r in rows if r['split']==split]
    for i,r in enumerate(group):
        yield r['product'], r['alias'], 1
        yield r['product'], r['confuser'], 0
        yield r['product'], group[i-1]['alias'], 0

vectorizer = TfidfVectorizer(analyzer='char_wb', ngram_range=(2,4))
vectorizer.fit([normalize(s) for a,b,_ in examples('train') for s in (a,b)])

def features(pairs):
    left,right = zip(*[(normalize(a),normalize(b)) for a,b in pairs])
    cos = vectorizer.transform(left).multiply(vectorizer.transform(right)).sum(axis=1)
    result = []
    for a,b,c in zip(left,right,np.asarray(cos).ravel()):
        x,y = set(a.split()),set(b.split())
        digits = lambda s: sorted(re.findall(r'\d+',s))
        result.append([c,len(x&y)/max(1,len(x|y)),SequenceMatcher(None,a,b).ratio(),
                       float(digits(a)!=digits(b)),float(x==y),
                       float(len(x)==len(y) and x!=y)])
    return result

train = list(examples('train'))
model = LogisticRegression(C=5, class_weight='balanced').fit(
    features([(a,b) for a,b,_ in train]), [y for _,_,y in train])
CUTOFF = 0.55

def scores(pairs):
    data = features(pairs)
    raw = model.predict_proba(data)[:,1]
    # Abstain if there is no shared token or specifications conflict.
    return np.array([0. if f[1]==0 or f[3] else p for p,f in zip(raw,data)])

def match(order,invoice):
    # A dummy column per order row lets the optimizer skip uncertain links.
    matrix = scores([(a,b) for a in order for b in invoice]).reshape(len(order),-1)
    weights = np.hstack([matrix, np.full((len(order),len(order)),CUTOFF)])
    ii,jj = linear_sum_assignment(weights,maximize=True)
    return {int(i):(int(j),round(float(matrix[i,j]),3))
            for i,j in zip(ii,jj) if j<len(invoice) and matrix[i,j]>=CUTOFF}

if __name__=='__main__':
    test = list(examples('test'))
    pairs = [(a,b) for a,b,_ in test]
    truth = [y for _,_,y in test]
    for name,pred in [('Raw equality',[int(a.lower()==b.lower()) for a,b in pairs]),
                      ('Normalized token sets',[int(set(normalize(a).split())==set(normalize(b).split())) for a,b in pairs]),
                      ('Logistic regression',scores(pairs)>=CUTOFF)]:
        print(name,classification_report(truth,pred,zero_division=0))
    for (a,b),y,p in zip(pairs,truth,scores(pairs)):
        if (p>=CUTOFF)!=y:
            print('Error',a,b,y,round(p,3))
