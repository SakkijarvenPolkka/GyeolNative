"""Uniform absolute error certificates for the v6 elementary recurrences.

Exact rational majorants include every specified rounded operation. At
each point the exact intermediate has magnitude <= M and its binary
approximation has absolute error <= E. The check uses no libm samples.
"""
from fractions import Fraction as Q
from math import factorial
import json


def certify(p, op):
    unit=Q(1,2**p)
    eta=Q(1,2**(150 if p==24 else 1075))
    one=(Q(1), Q(0))

    def rounded(m,e):
        assert 0 <= m+e < 1024  # comfortably finite in either format
        return m,e+unit*(m+e)+eta

    def multiply(a,b):
        x,e=a
        y,f=b
        return rounded(x*y,x*f+y*e+e*f)

    def quotient(a,k):
        assert 0 < k < 2**p  # the integer divisor is exact
        return rounded(a[0]/k,a[1]/k)

    def combine(a,b):
        return rounded(a[0]+b[0],a[1]+b[1])

    k=0
    upper=8*2**p
    while upper>1:
        if op=='log':
            upper=(upper+8)//9
            k+=2
        else:
            k+=1
            upper=(upper*2+k-1)//k
    degree=k-1
    n=degree
    if op=='log':
        # z=(x-1)/(x+1), 1/2<=x<=2. The denominator is at least 3/2.
        # Use |z|<=1/3 when propagating denominator error.
        num_err=rounded(Q(1),0)[1]
        den_err=rounded(Q(3),0)[1]
        z=rounded(Q(1,3),(num_err+den_err/3)/(Q(3,2)-den_err))
        square=multiply(z,z)
        y=quotient(one,n)
        while n>1:
            n-=2
            y=combine(quotient(one,n),multiply(square,y))
        _,error=multiply(combine(z,z),y)
        tail=2*Q(1,3)**(degree+2)/((degree+2)*(1-Q(1,9)))
    else:
        x=(Q(2),Q(0))
        y=one
        # All derivatives of sin and cos are <=1 in magnitude. exp(2)<8.
        tail=Q((8 if op=='exp' else 1)*2**k,factorial(k))
        if op=='exp':
            while n>0:
                y=combine(one,quotient(multiply(x,y),n))
                n-=1
        else:
            square=multiply(x,x)
            if (degree%2==1)!=(op=='sin'):
                degree-=1
            # Coefficients of the other parity vanish in the Taylor
            # polynomial of order k-1, so its remainder still starts at k.
            n=degree
            while n>=2:
                y=combine(one,quotient(multiply(square,y),n*(n-1)))
                n-=2
            if op=='sin':
                y=multiply(x,y)
        error=y[1]
    assert tail<=unit
    total=error+tail
    assert total < 128*unit
    # Round the published dyadic upper bound upwards using integers.
    return dict(degree=degree,absoluteErrorNumerator=-(-total//unit),
                absoluteErrorDenominator=2**p)


if __name__=='__main__':
    if not __debug__: raise SystemExit('enable assertions')
    bounds={f'f{w}{op}':certify(p,op) for w,p in [(32,24),(64,53)]
            for op in ['sin','cos','exp','log']}
    print(json.dumps(dict(passed=len(bounds),bounds=bounds)))
